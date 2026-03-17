// kube-observer: always-on Kubernetes resource watcher.
// Normalizes cluster state into Postgres and publishes change events to Redis.
// Read-only cluster access. No LLM calls. No user-facing API.
package main

import (
	"context"
	"fmt"
	"os"
	"os/signal"
	"syscall"

	"go.uber.org/zap"
	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/runtime"
	clientgoscheme "k8s.io/client-go/kubernetes/scheme"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/healthz"

	"github.com/clear-route/kube-crawler/observer/internal/store"
	"github.com/clear-route/kube-crawler/observer/internal/watcher"
)

func main() {
	log, _ := zap.NewProduction()
	defer log.Sync()

	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer cancel()

	if err := run(ctx, log); err != nil {
		log.Fatal("observer failed", zap.Error(err))
	}
}

func run(ctx context.Context, log *zap.Logger) error {
	pgDSN := requireEnv("POSTGRES_DSN")
	redisAddr := getEnv("REDIS_ADDR", "redis:6379")
	redisPassword := getEnv("REDIS_PASSWORD", "")

	pg, err := store.NewPGStore(ctx, pgDSN)
	if err != nil {
		return fmt.Errorf("postgres: %w", err)
	}
	defer pg.Close()

	redis := store.NewRedisStore(redisAddr, redisPassword, 0)
	if err := redis.Ping(ctx); err != nil {
		return fmt.Errorf("redis: %w", err)
	}
	defer redis.Close()

	scheme := runtime.NewScheme()
	_ = clientgoscheme.AddToScheme(scheme)
	_ = corev1.AddToScheme(scheme)
	_ = appsv1.AddToScheme(scheme)

	mgr, err := ctrl.NewManager(ctrl.GetConfigOrDie(), ctrl.Options{
		Scheme:                 scheme,
		HealthProbeBindAddress: ":8081",
		LeaderElection:         false, // single replica observer
	})
	if err != nil {
		return fmt.Errorf("manager: %w", err)
	}

	if err := mgr.AddHealthzCheck("healthz", healthz.Ping); err != nil {
		return err
	}
	if err := mgr.AddReadyzCheck("readyz", healthz.Ping); err != nil {
		return err
	}

	deps := watcher.Deps{PG: pg, Redis: redis, Log: log}
	if err := watcher.RegisterAll(mgr, deps); err != nil {
		return fmt.Errorf("register watchers: %w", err)
	}

	log.Info("kube-observer starting")
	return mgr.Start(ctx)
}

func requireEnv(key string) string {
	v := os.Getenv(key)
	if v == "" {
		fmt.Fprintf(os.Stderr, "required env var %s not set\n", key)
		os.Exit(1)
	}
	return v
}

func getEnv(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
