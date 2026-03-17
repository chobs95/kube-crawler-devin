// Package store handles writes to Postgres from the observer.
package store

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/clear-route/kube-crawler/observer/internal/normalizer"
)

// PGStore writes normalized facts to Postgres.
type PGStore struct {
	pool *pgxpool.Pool
}

func NewPGStore(ctx context.Context, dsn string) (*PGStore, error) {
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		return nil, fmt.Errorf("pgxpool.New: %w", err)
	}
	if err := pool.Ping(ctx); err != nil {
		return nil, fmt.Errorf("postgres ping: %w", err)
	}
	return &PGStore{pool: pool}, nil
}

func (s *PGStore) Close() {
	s.pool.Close()
}

// UpsertResource inserts or updates a resource_state row.
func (s *PGStore) UpsertResource(ctx context.Context, f normalizer.ResourceFact) error {
	factsJSON, err := json.Marshal(f.Facts)
	if err != nil {
		return fmt.Errorf("marshal facts: %w", err)
	}

	_, err = s.pool.Exec(ctx, `
		INSERT INTO resource_state
			(namespace, kind, name, uid, resource_version, phase, ready, healthy,
			 restart_count, image, owner_kind, owner_name, node_name, facts, observed_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
		ON CONFLICT (namespace, kind, name) DO UPDATE SET
			uid              = EXCLUDED.uid,
			resource_version = EXCLUDED.resource_version,
			phase            = EXCLUDED.phase,
			ready            = EXCLUDED.ready,
			healthy          = EXCLUDED.healthy,
			restart_count    = EXCLUDED.restart_count,
			image            = EXCLUDED.image,
			owner_kind       = EXCLUDED.owner_kind,
			owner_name       = EXCLUDED.owner_name,
			node_name        = EXCLUDED.node_name,
			facts            = EXCLUDED.facts,
			observed_at      = EXCLUDED.observed_at
	`,
		f.Namespace, f.Kind, f.Name, f.UID, f.ResourceVersion,
		f.Phase, f.Ready, f.Healthy,
		f.RestartCount, f.Image, f.OwnerKind, f.OwnerName, f.NodeName,
		factsJSON, f.ObservedAt,
	)
	return err
}

// DeleteResource removes a resource_state row (on DELETE informer event).
func (s *PGStore) DeleteResource(ctx context.Context, namespace, kind, name string) error {
	_, err := s.pool.Exec(ctx,
		`DELETE FROM resource_state WHERE namespace=$1 AND kind=$2 AND name=$3`,
		namespace, kind, name,
	)
	return err
}

// UpsertEvent inserts or updates an event_timeline row.
func (s *PGStore) UpsertEvent(ctx context.Context, e normalizer.EventFact) error {
	_, err := s.pool.Exec(ctx, `
		INSERT INTO event_timeline
			(namespace, involved_kind, involved_name, reason, message,
			 severity, count, first_time, last_time, source_component)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (namespace, involved_kind, involved_name, reason, message) DO UPDATE SET
			severity         = EXCLUDED.severity,
			count            = EXCLUDED.count,
			first_time       = LEAST(event_timeline.first_time, EXCLUDED.first_time),
			last_time        = EXCLUDED.last_time,
			source_component = EXCLUDED.source_component
	`,
		e.Namespace, e.InvolvedKind, e.InvolvedName, e.Reason, e.Message,
		e.Severity, e.Count, e.FirstTime, e.LastTime, e.SourceComponent,
	)
	return err
}

// UpsertNode inserts or updates a node_state row.
func (s *PGStore) UpsertNode(ctx context.Context, f normalizer.NodeFact) error {
	taintsJSON, _ := json.Marshal(f.Taints)
	capJSON, _ := json.Marshal(f.Capacity)
	allocJSON, _ := json.Marshal(f.Allocatable)

	_, err := s.pool.Exec(ctx, `
		INSERT INTO node_state
			(name, ready, schedulable, pressure_memory, pressure_disk, pressure_pid,
			 taints, capacity, allocatable, observed_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (name) DO UPDATE SET
			ready            = EXCLUDED.ready,
			schedulable      = EXCLUDED.schedulable,
			pressure_memory  = EXCLUDED.pressure_memory,
			pressure_disk    = EXCLUDED.pressure_disk,
			pressure_pid     = EXCLUDED.pressure_pid,
			taints           = EXCLUDED.taints,
			capacity         = EXCLUDED.capacity,
			allocatable      = EXCLUDED.allocatable,
			observed_at      = EXCLUDED.observed_at
	`,
		f.Name, f.Ready, f.Schedulable,
		f.PressureMemory, f.PressureDisk, f.PressurePID,
		taintsJSON, capJSON, allocJSON, f.ObservedAt,
	)
	return err
}
