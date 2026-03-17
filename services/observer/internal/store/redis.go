package store

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/redis/go-redis/v9"

	"github.com/clear-route/kube-crawler/observer/internal/normalizer"
)

const (
	resourceCacheTTL = 5 * time.Minute
	changeChannel    = "resource.changes"
)

// RedisStore handles hot-cache writes and pub/sub publishing.
type RedisStore struct {
	client *redis.Client
}

func NewRedisStore(addr, password string, db int) *RedisStore {
	return &RedisStore{
		client: redis.NewClient(&redis.Options{
			Addr:     addr,
			Password: password,
			DB:       db,
		}),
	}
}

func (r *RedisStore) Ping(ctx context.Context) error {
	return r.client.Ping(ctx).Err()
}

func (r *RedisStore) Close() error {
	return r.client.Close()
}

// CacheResource writes a ResourceFact to Redis with a short TTL.
// Key: resource:{namespace}:{kind}:{name}
func (r *RedisStore) CacheResource(ctx context.Context, f normalizer.ResourceFact) error {
	data, err := json.Marshal(f)
	if err != nil {
		return fmt.Errorf("marshal: %w", err)
	}
	key := fmt.Sprintf("resource:%s:%s:%s", f.Namespace, f.Kind, f.Name)
	return r.client.Set(ctx, key, data, resourceCacheTTL).Err()
}

// DeleteCachedResource removes a resource from the hot cache.
func (r *RedisStore) DeleteCachedResource(ctx context.Context, namespace, kind, name string) error {
	key := fmt.Sprintf("resource:%s:%s:%s", namespace, kind, name)
	return r.client.Del(ctx, key).Err()
}

// PublishChange sends a lightweight change notification on the resource.changes channel.
func (r *RedisStore) PublishChange(ctx context.Context, event normalizer.ChangeEvent) error {
	data, err := json.Marshal(event)
	if err != nil {
		return fmt.Errorf("marshal change event: %w", err)
	}
	return r.client.Publish(ctx, changeChannel, data).Err()
}
