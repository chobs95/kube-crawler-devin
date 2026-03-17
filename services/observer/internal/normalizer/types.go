// Package normalizer converts raw Kubernetes objects into compact, queryable facts.
// Raw objects are never stored directly — only the normalized subset needed for
// diagnosis and context assembly.
package normalizer

import "time"

// ResourceFact is the normalized representation of any Kubernetes resource.
// It is upserted into resource_state on every informer event.
type ResourceFact struct {
	Namespace       string            `json:"namespace"`
	Kind            string            `json:"kind"`
	Name            string            `json:"name"`
	UID             string            `json:"uid"`
	ResourceVersion string            `json:"resource_version"`
	Phase           string            `json:"phase,omitempty"`
	Ready           bool              `json:"ready"`
	Healthy         bool              `json:"healthy"`
	RestartCount    int32             `json:"restart_count,omitempty"`
	Image           string            `json:"image,omitempty"`
	OwnerKind       string            `json:"owner_kind,omitempty"`
	OwnerName       string            `json:"owner_name,omitempty"`
	NodeName        string            `json:"node_name,omitempty"`
	Facts           map[string]any    `json:"facts"` // resource-specific extra fields
	ObservedAt      time.Time         `json:"observed_at"`
}

// EventFact is the normalized representation of a Kubernetes Event.
type EventFact struct {
	Namespace         string    `json:"namespace"`
	InvolvedKind      string    `json:"involved_kind"`
	InvolvedName      string    `json:"involved_name"`
	Reason            string    `json:"reason"`
	Message           string    `json:"message"`
	Severity          string    `json:"severity"` // Normal | Warning | Critical
	Count             int32     `json:"count"`
	FirstTime         time.Time `json:"first_time"`
	LastTime          time.Time `json:"last_time"`
	SourceComponent   string    `json:"source_component,omitempty"`
}

// NodeFact is the normalized representation of a Kubernetes Node.
type NodeFact struct {
	Name            string         `json:"name"`
	Ready           bool           `json:"ready"`
	Schedulable     bool           `json:"schedulable"`
	PressureMemory  bool           `json:"pressure_memory"`
	PressureDisk    bool           `json:"pressure_disk"`
	PressurePID     bool           `json:"pressure_pid"`
	Taints          []TaintFact    `json:"taints,omitempty"`
	Capacity        map[string]string `json:"capacity,omitempty"`
	Allocatable     map[string]string `json:"allocatable,omitempty"`
	ObservedAt      time.Time      `json:"observed_at"`
}

type TaintFact struct {
	Key    string `json:"key"`
	Value  string `json:"value,omitempty"`
	Effect string `json:"effect"`
}

// ChangeEvent is published to Redis pub/sub when a resource changes.
// Consumers (orchestrator hot cache, summarizer) subscribe and refresh.
type ChangeEvent struct {
	Kind      string `json:"kind"`
	Namespace string `json:"namespace"`
	Name      string `json:"name"`
	Action    string `json:"action"` // added | updated | deleted
}

// DeploymentFacts are stored in ResourceFact.Facts for Deployment kind.
type DeploymentFacts struct {
	Desired             int32  `json:"desired"`
	Ready               int32  `json:"ready"`
	Updated             int32  `json:"updated"`
	Available           int32  `json:"available"`
	ObservedGeneration  int64  `json:"observed_generation"`
	SpecGeneration      int64  `json:"spec_generation"`
	RolloutProgressing  bool   `json:"rollout_progressing"`
	Paused              bool   `json:"paused"`
	Image               string `json:"image"`
}

// PodFacts are stored in ResourceFact.Facts for Pod kind.
type PodFacts struct {
	Phase           string `json:"phase"`
	Reason          string `json:"reason,omitempty"`    // CrashLoopBackOff, OOMKilled, etc.
	ReadinessReady  bool   `json:"readiness_ready"`
	ContainerCount  int    `json:"container_count"`
	RestartCount    int32  `json:"restart_count"`
	WaitingReason   string `json:"waiting_reason,omitempty"`
	Image           string `json:"image"`
	StartTime       string `json:"start_time,omitempty"`
}
