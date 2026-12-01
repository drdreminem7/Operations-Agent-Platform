package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/signal"
	"strconv"
	"sync"
	"syscall"
	"time"
)

const maxPeers = 1024

type limitWindow struct {
	end  time.Time
	used int
}

type limiter struct {
	mu      sync.Mutex
	entries map[string]limitWindow
	rate    int
}

func (l *limiter) allow(peer string, now time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	item, exists := l.entries[peer]
	if !exists && len(l.entries) >= maxPeers {
		for key, window := range l.entries {
			if !now.Before(window.end) {
				delete(l.entries, key)
			}
		}
		if len(l.entries) >= maxPeers {
			return false
		}
	}
	if !now.Before(item.end) {
		item = limitWindow{end: now.Add(time.Second)}
	}
	if item.used >= l.rate {
		return false
	}
	item.used++
	l.entries[peer] = item
	return true
}

type gateway struct {
	proxy   *httputil.ReverseProxy
	rates   limiter
	maxBody int64
	slots   chan struct{}
}

func newGateway(upstream *url.URL, rate int, maxBody int64, concurrency int) *gateway {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	transport.ResponseHeaderTimeout = 135 * time.Second
	transport.MaxIdleConnsPerHost = 32
	proxy := &httputil.ReverseProxy{
		Transport: transport,
		Rewrite: func(request *httputil.ProxyRequest) {
			request.SetURL(upstream)
			request.SetXForwarded()
			request.Out.Header.Del("X-Forwarded-Host")
			request.Out.Header.Set("X-Request-ID", request.In.Header.Get("X-Request-ID"))
		},
		ModifyResponse: func(response *http.Response) error {
			response.Header.Del("X-Request-ID")
			return nil
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			slog.Warn("upstream request failed", "request_id", r.Header.Get("X-Request-ID"))
			http.Error(w, "Upstream unavailable", http.StatusBadGateway)
		},
	}
	return &gateway{
		proxy:   proxy,
		rates:   limiter{entries: make(map[string]limitWindow), rate: rate},
		maxBody: maxBody,
		slots:   make(chan struct{}, concurrency),
	}
}

func (g *gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	nonce := make([]byte, 16)
	if _, err := rand.Read(nonce); err != nil {
		http.Error(w, "Unavailable", http.StatusServiceUnavailable)
		return
	}
	requestID := hex.EncodeToString(nonce)
	w.Header().Set("X-Request-ID", requestID)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if r.Method == http.MethodGet && r.URL.Path == "/_gateway/health" {
		w.WriteHeader(http.StatusNoContent)
		return
	}
	select {
	case g.slots <- struct{}{}:
		defer func() { <-g.slots }()
	default:
		w.Header().Set("Retry-After", "1")
		http.Error(w, "Gateway is busy", http.StatusServiceUnavailable)
		return
	}
	peer, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		peer = "unknown"
	}
	if !g.rates.allow(peer, time.Now()) {
		w.Header().Set("Retry-After", "1")
		http.Error(w, "Too many requests", http.StatusTooManyRequests)
		return
	}
	if r.Method == http.MethodConnect || r.Header.Get("Upgrade") != "" {
		http.Error(w, "Protocol unavailable", http.StatusBadRequest)
		return
	}
	if r.ContentLength > g.maxBody {
		http.Error(w, "Request body too large", http.StatusRequestEntityTooLarge)
		return
	}
	if r.Body != nil && r.Body != http.NoBody {
		reqBody, err := io.ReadAll(http.MaxBytesReader(w, r.Body, g.maxBody))
		r.Body.Close()
		if err != nil {
			var tooLarge *http.MaxBytesError
			if errors.As(err, &tooLarge) {
				http.Error(w, "Request body too large", http.StatusRequestEntityTooLarge)
			} else {
				http.Error(w, "Invalid request body", http.StatusBadRequest)
			}
			return
		}
		r.Body = io.NopCloser(bytes.NewReader(reqBody))
		r.ContentLength = int64(len(reqBody))
	}
	r.Header.Set("X-Request-ID", requestID)
	g.proxy.ServeHTTP(w, r)
}

func configuredURL(raw string) (*url.URL, error) {
	upstream, err := url.Parse(raw)
	if err != nil || upstream.Host == "" ||
		(upstream.Scheme != "http" && upstream.Scheme != "https") ||
		upstream.User != nil || upstream.RawQuery != "" || upstream.Fragment != "" ||
		(upstream.Path != "" && upstream.Path != "/") {
		return nil, errors.New("gateway upstream requires an HTTP(S) origin")
	}
	return upstream, nil
}

func readInt(name string, fallback, low, high int) int {
	value := os.Getenv(name)
	if value == "" {
		return fallback
	}
	number, err := strconv.Atoi(value)
	if err != nil || number < low || number > high {
		slog.Error("invalid configuration", "name", name)
		os.Exit(2)
	}
	return number
}

func main() {
	address := os.Getenv("AI_OPS_GATEWAY_LISTEN")
	if address == "" {
		address = "127.0.0.1:8080"
	}
	rawURL := os.Getenv("AI_OPS_GATEWAY_UPSTREAM")
	if rawURL == "" {
		rawURL = "http://127.0.0.1:8010"
	}
	upstream, err := configuredURL(rawURL)
	if err != nil {
		slog.Error("invalid gateway upstream")
		os.Exit(2)
	}
	rate := readInt("AI_OPS_GATEWAY_REQUESTS_PER_SECOND", 60, 1, 10000)
	body := readInt("AI_OPS_GATEWAY_MAX_REQUEST_BYTES", 65536, 1024, 1048576)
	concurrency := readInt("AI_OPS_GATEWAY_MAX_CONCURRENCY", 64, 1, 512)
	server := &http.Server{
		Addr:              address,
		Handler:           newGateway(upstream, rate, int64(body), concurrency),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      145 * time.Second,
		IdleTimeout:       30 * time.Second,
		MaxHeaderBytes:    16384,
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	exited := make(chan error, 1)
	go func() { exited <- server.ListenAndServe() }()
	slog.Info("gateway started", "listen", address)
	select {
	case err := <-exited:
		if !errors.Is(err, http.ErrServerClosed) {
			slog.Error("gateway server failed", "error", err)
			os.Exit(1)
		}
	case <-ctx.Done():
		drain, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		if err := server.Shutdown(drain); err != nil {
			slog.Error("gateway shutdown failed", "error", err)
			os.Exit(1)
		}
	}
}
