import { Icon, type IconName } from "./Icon";
import { SEV_LABEL, STATUS_LABEL } from "../lib";
import type { OrderStatus, Severity } from "../types";

const SEV_ICON: Record<Severity, IconName> = { info: "info", warn: "alert", critical: "critical" };
const ST_ICON: Record<OrderStatus, IconName> = { en_route: "truck", delivered: "ok", held: "critical", at_risk: "alert" };
const ST_SEV: Record<OrderStatus, string> = { en_route: "info", delivered: "ok", held: "critical", at_risk: "warn" };

/** Severity is always icon, word and colour together. */
export function SevBadge({ severity }: { severity: Severity }) {
  return <span className="sev-tag" data-level={severity}><Icon name={SEV_ICON[severity]} size={14} />{SEV_LABEL[severity]}</span>;
}
export function StatusBadge({ status }: { status: OrderStatus }) {
  return <span className="sev-tag" data-level={ST_SEV[status]}><Icon name={ST_ICON[status]} size={14} />{STATUS_LABEL[status]}</span>;
}
