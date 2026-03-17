package normalizer

import (
	"time"

	corev1 "k8s.io/api/core/v1"
)

// NormalizeEvent converts a raw corev1.Event into an EventFact.
func NormalizeEvent(e *corev1.Event) EventFact {
	severity := "Normal"
	if e.Type == corev1.EventTypeWarning {
		severity = "Warning"
	}
	if isCriticalReason(e.Reason) {
		severity = "Critical"
	}

	firstTime := e.FirstTimestamp.UTC()
	lastTime := e.LastTimestamp.UTC()
	if lastTime.IsZero() {
		lastTime = time.Now().UTC()
	}
	if firstTime.IsZero() {
		firstTime = lastTime
	}

	return EventFact{
		Namespace:       e.Namespace,
		InvolvedKind:    e.InvolvedObject.Kind,
		InvolvedName:    e.InvolvedObject.Name,
		Reason:          e.Reason,
		Message:         truncate(e.Message, 512),
		Severity:        severity,
		Count:           e.Count,
		FirstTime:       firstTime,
		LastTime:        lastTime,
		SourceComponent: e.Source.Component,
	}
}

// isCriticalReason flags reasons that indicate a hard failure worth escalating.
func isCriticalReason(reason string) bool {
	critical := map[string]bool{
		"OOMKilling":         true,
		"SystemOOM":          true,
		"NodeNotReady":       true,
		"Evicted":            true,
		"FailedScheduling":   true,
		"BackOff":            true,
		"CrashLoopBackOff":   true,
	}
	return critical[reason]
}

func truncate(s string, max int) string {
	if len(s) <= max {
		return s
	}
	return s[:max] + "…"
}
