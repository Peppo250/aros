import { gradeMeta, runStatusMeta, stageStatusMeta } from '../lib/format';
import { Badge } from './ui';

export function RunStatusBadge({ status }) {
  const m = runStatusMeta(status);
  return (
    <Badge tone={m.tone} live={m.live} title={m.detail ? `Last milestone: ${m.detail}` : undefined}>
      {m.label}
    </Badge>
  );
}

export function StageStatusBadge({ status, label }) {
  const m = stageStatusMeta(status);
  return (
    <Badge tone={m.tone} live={m.live}>
      {label || m.label}
    </Badge>
  );
}

export function GradeBadge({ grade, score }) {
  const m = gradeMeta(grade);
  if (!m) return null;
  return (
    <Badge tone={m.tone} title="Quality grade from AROS's checks">
      Quality: {m.label}
      {score != null && <span className="tabular-nums opacity-80">· {Math.round(score)}</span>}
    </Badge>
  );
}
