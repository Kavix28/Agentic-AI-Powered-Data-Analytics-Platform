import { CheckCircle2, Eye, ShieldAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { DatasetSummary, RelationshipSchema } from "@/types/api";

interface RelationshipGraphProps {
  datasets: DatasetSummary[];
  relationships: RelationshipSchema[];
  selectedRelId?: string | null;
  onSelectRelationship?: (rel: RelationshipSchema) => void;
  onPreviewJoin?: (rel: RelationshipSchema) => void;
}

export function RelationshipGraph({
  datasets,
  relationships,
  selectedRelId,
  onSelectRelationship,
  onPreviewJoin,
}: RelationshipGraphProps) {
  if (datasets.length === 0) {
    return null;
  }

  // Deterministic circular/grid layout with zero external graph library bloat
  const width = 760;
  const height = Math.max(270, datasets.length > 3 ? 340 : 280);
  const cx = width / 2;
  const cy = height / 2;
  const rx = Math.min(250, width * 0.35);
  const ry = Math.min(115, height * 0.38);

  const positions = new Map<string, { x: number; y: number }>();
  datasets.forEach((ds, idx) => {
    if (datasets.length === 1) {
      positions.set(ds.dataset_id, { x: cx, y: cy });
    } else if (datasets.length === 2) {
      positions.set(ds.dataset_id, { x: idx === 0 ? 175 : width - 175, y: cy });
    } else {
      const angle = (2 * Math.PI * idx) / datasets.length - Math.PI / 2;
      positions.set(ds.dataset_id, {
        x: Math.round(cx + rx * Math.cos(angle)),
        y: Math.round(cy + ry * Math.sin(angle)),
      });
    }
  });

  const keyColsByDataset = new Map<string, Set<string>>();
  for (const r of relationships) {
    if (!keyColsByDataset.has(r.left_dataset_id)) keyColsByDataset.set(r.left_dataset_id, new Set());
    if (!keyColsByDataset.has(r.right_dataset_id)) keyColsByDataset.set(r.right_dataset_id, new Set());
    keyColsByDataset.get(r.left_dataset_id)?.add(r.left_column);
    keyColsByDataset.get(r.right_dataset_id)?.add(r.right_column);
  }

  return (
    <div className="space-y-3 rounded-xl border border-border bg-muted/20 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-semibold text-foreground">
          Multi-File Relationship Explorer ({datasets.length} table(s), {relationships.length} edge(s))
        </span>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-4 rounded bg-teal-500" /> Confirmed
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-4 rounded border border-dashed border-amber-500" />{" "}
            Candidate / Risk
          </span>
        </div>
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label="Dataset relationship graph"
          className="h-auto min-w-[520px] w-full rounded-lg border border-border bg-background"
        >
          <defs>
            <marker id="arrow-ok" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
              <polygon points="0 0, 8 3, 0 6" fill="#14B8A6" />
            </marker>
            <marker id="arrow-warn" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
              <polygon points="0 0, 8 3, 0 6" fill="#F59E0B" />
            </marker>
          </defs>

          {relationships.map((rel, idx) => {
            const p1 = positions.get(rel.left_dataset_id);
            const p2 = positions.get(rel.right_dataset_id);
            if (!p1 || !p2) return null;
            const mx = (p1.x + p2.x) / 2;
            const offset = idx % 2 === 0 ? -24 : 26;
            const my = (p1.y + p2.y) / 2 + offset;
            const labelY = my + (offset < 0 ? -6 : 10);
            const isSelected = rel.relationship_id === selectedRelId;
            const isRisky = rel.cardinality === "many_to_many" || !rel.confirmed;
            const stroke = isRisky ? "#F59E0B" : "#14B8A6";
            const label = `${rel.left_column}=${rel.right_column} (${rel.cardinality.replace(/_/g, ":")} • ${Math.round(rel.confidence_score * 100)}%)`;

            return (
              <g
                key={rel.relationship_id}
                onClick={() => onSelectRelationship?.(rel)}
                className="cursor-pointer"
              >
                <path
                  d={`M ${p1.x} ${p1.y} Q ${mx} ${my} ${p2.x} ${p2.y}`}
                  fill="none"
                  stroke={stroke}
                  strokeWidth={isSelected ? 3 : 2}
                  strokeDasharray={rel.confirmed ? undefined : "6 4"}
                  markerEnd={isRisky ? "url(#arrow-warn)" : "url(#arrow-ok)"}
                />
                <rect
                  x={mx - 94}
                  y={labelY - 12}
                  width={188}
                  height={20}
                  rx={6}
                  fill="currentColor"
                  className="text-card stroke-border"
                  strokeWidth={1}
                />
                <text
                  x={mx}
                  y={labelY + 2}
                  textAnchor="middle"
                  fontSize="10"
                  className="fill-foreground font-mono"
                >
                  {label.slice(0, 34)}
                </text>
              </g>
            );
          })}

          {datasets.map((ds) => {
            const pos = positions.get(ds.dataset_id);
            if (!pos) return null;
            const keyCols = keyColsByDataset.get(ds.dataset_id) ?? new Set<string>();
            const idColNames = ds.columns
              .filter((c) => keyCols.has(c.column_name) || c.classification === "identifier")
              .slice(0, 2)
              .map((c) => c.column_name);

            return (
              <g key={ds.dataset_id} transform={`translate(${pos.x - 86}, ${pos.y - 36})`}>
                <rect
                  width={172}
                  height={72}
                  rx={10}
                  className="fill-card stroke-border"
                  strokeWidth={1.5}
                />
                <rect width={172} height={22} rx={10} fill="#14B8A6" fillOpacity={0.18} />
                <text
                  x={10}
                  y={15}
                  fontSize="11"
                  fontWeight="600"
                  className="fill-foreground font-mono"
                >
                  {ds.table_name.slice(0, 20)}
                </text>
                <text x={10} y={38} fontSize="10" className="fill-muted-foreground">
                  {ds.row_count.toLocaleString()} rows • {ds.column_count} cols
                </text>
                <text x={10} y={56} fontSize="10" className="fill-teal-600 dark:fill-teal-400 font-mono">
                  {idColNames.length > 0 ? `Keys: ${idColNames.join(", ").slice(0, 20)}` : "No ID keys"}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {relationships.length > 0 && onPreviewJoin && (
        <div className="flex flex-wrap items-center gap-2">
          {relationships.map((rel) => (
            <Button
              key={rel.relationship_id}
              type="button"
              size="sm"
              variant={rel.relationship_id === selectedRelId ? "default" : "outline"}
              onClick={() => onPreviewJoin(rel)}
              className="h-7 gap-1.5 text-[11px]"
            >
              {rel.confirmed ? (
                <CheckCircle2 className="h-3 w-3 text-emerald-500" />
              ) : (
                <ShieldAlert className="h-3 w-3 text-amber-500" />
              )}
              <Eye className="h-3 w-3" />
              Preview {rel.left_table}.{rel.left_column} = {rel.right_table}.{rel.right_column}
              <Badge variant="neutral" className="ml-1 px-1 py-0 text-[9px]">
                {rel.cardinality}
              </Badge>
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}
