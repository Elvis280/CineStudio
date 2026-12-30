import { useMemo, useState } from 'react';
import { ExternalLink, Minus, Plus, RotateCcw } from 'lucide-react';
import { ArchitectureComponent } from '../api/client';

interface Connection {
  source_component_id: string;
  target_component_id: string;
  label?: string;
}

interface Props {
  components: ArchitectureComponent[];
  connections: Connection[];
  providerName?: string;
  versionStatus?: string;
  ghRepoUrl: string;
  commitSha?: string;
  selectedId: string | null;
  onSelect: (comp: ArchitectureComponent | null) => void;
}

interface NodePos {
  comp: ArchitectureComponent;
  x: number;
  y: number;
  w: number;
  h: number;
  cx: number;
  cy: number;
}

interface GroupBox {
  name: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

function layoutArchitecture(components: ArchitectureComponent[]) {
  const nodeW = 228;
  const nodeH = 68;
  const padX = 24;
  const padTop = 44;
  const padBottom = 22;
  const gapX = 22;
  const gapY = 20;
  const groupGapX = 40;
  const groupGapY = 36;
  const maxCols = 3;

  const grouped = new Map<string, ArchitectureComponent[]>();
  for (const c of components) {
    const g = (c.group || 'Core Components').trim();
    if (!grouped.has(g)) grouped.set(g, []);
    grouped.get(g)!.push(c);
  }
  const groups = Array.from(grouped.entries());
  const groupCols = groups.length > 2 ? 2 : Math.max(1, groups.length);

  const nodes = new Map<string, NodePos>();
  const groupBoxes: GroupBox[] = [];
  let rowY = 28;
  let totalW = 0;

  for (let i = 0; i < groups.length; i += groupCols) {
    const row = groups.slice(i, i + groupCols);
    let curX = 28;
    let maxRowH = 0;

    for (const [name, list] of row) {
      const cols = Math.min(maxCols, Math.max(1, list.length));
      const rows = Math.ceil(list.length / cols);
      const gw = padX * 2 + cols * nodeW + (cols - 1) * gapX;
      const gh = padTop + padBottom + rows * nodeH + (rows - 1) * gapY;
      groupBoxes.push({ name, x: curX, y: rowY, w: gw, h: gh });

      list.forEach((comp, idx) => {
        const col = idx % cols;
        const r = Math.floor(idx / cols);
        const x = curX + padX + col * (nodeW + gapX);
        const y = rowY + padTop + r * (nodeH + gapY);
        nodes.set(comp.id, { comp, x, y, w: nodeW, h: nodeH, cx: x + nodeW / 2, cy: y + nodeH / 2 });
      });

      curX += gw + groupGapX;
      maxRowH = Math.max(maxRowH, gh);
    }

    totalW = Math.max(totalW, curX - groupGapX + 28);
    rowY += maxRowH + groupGapY;
  }

  return { nodes, groupBoxes, width: Math.max(640, totalW), height: Math.max(260, rowY) };
}

function edgePath(src: NodePos, dst: NodePos): string {
  const dx = dst.cx - src.cx, dy = dst.cy - src.cy;
  if (src === dst) {
    return `M ${src.cx + src.w / 2} ${src.cy} C ${src.x + src.w + 36} ${src.cy}, ${src.cx} ${src.y - 36}, ${src.cx} ${src.y - 3}`;
  }
  if (Math.abs(dx) >= Math.abs(dy)) {
    const direction = Math.sign(dx);
    const sx = src.cx + direction * src.w / 2;
    const tx = dst.cx - direction * (dst.w / 2 + 3);
    const mx = (sx + tx) / 2;
    return `M ${sx} ${src.cy} C ${mx} ${src.cy}, ${mx} ${dst.cy}, ${tx} ${dst.cy}`;
  }
  const direction = Math.sign(dy);
  const sy = src.cy + direction * src.h / 2;
  const ty = dst.cy - direction * (dst.h / 2 + 3);
  const my = (sy + ty) / 2;
  return `M ${src.cx} ${sy} C ${src.cx} ${my}, ${dst.cx} ${my}, ${dst.cx} ${ty}`;
}

export function ArchitectureMap({
  components,
  connections,
  providerName = 'gitdiagram',
  versionStatus = 'unknown',
  ghRepoUrl,
  commitSha,
  selectedId,
  onSelect,
}: Props) {
  const [zoom, setZoom] = useState(1);

  const layout = useMemo(() => layoutArchitecture(components), [components]);
  const validConnections = useMemo(
    () => connections.filter((c) => layout.nodes.has(c.source_component_id) && layout.nodes.has(c.target_component_id)),
    [connections, layout.nodes],
  );

  const activeId = selectedId && layout.nodes.has(selectedId) ? selectedId : null;
  const activeNode = activeId ? layout.nodes.get(activeId)!.comp : null;

  const { neighbors, incomingNames, outgoingNames } = useMemo(() => {
    const nb = new Set<string>();
    const inc: string[] = [];
    const out: string[] = [];
    if (activeId) {
      nb.add(activeId);
      for (const c of validConnections) {
        if (c.source_component_id === activeId) {
          nb.add(c.target_component_id);
          const name = layout.nodes.get(c.target_component_id)?.comp.name || c.target_component_id;
          out.push(c.label ? `${name} (${c.label})` : name);
        } else if (c.target_component_id === activeId) {
          nb.add(c.source_component_id);
          const name = layout.nodes.get(c.source_component_id)?.comp.name || c.source_component_id;
          inc.push(c.label ? `${name} (${c.label})` : name);
        }
      }
    }
    return { neighbors: nb, incomingNames: inc, outgoingNames: out };
  }, [activeId, validConnections, layout.nodes]);

  return (
    <div style={{ marginTop: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: '1.15rem' }}>Architecture Map</h2>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 6 }}>
            <span className="badge badge-teal">{providerName}</span>
            <span className="badge">version: {versionStatus}</span>
            <span className="badge">{components.length} components · {validConnections.length} connections</span>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          <button type="button" className="btn btn-sm" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.6, Number((z - 0.15).toFixed(2))))}>
            <Minus size={14} />
          </button>
          <span className="mono" style={{ fontSize: '0.82rem', minWidth: 44, textAlign: 'center' }}>{Math.round(zoom * 100)}%</span>
          <button type="button" className="btn btn-sm" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(2, Number((z + 0.15).toFixed(2))))}>
            <Plus size={14} />
          </button>
          <button type="button" className="btn btn-sm" aria-label="Reset zoom" onClick={() => setZoom(1)}>
            <RotateCcw size={14} />
          </button>
        </div>
      </div>

      <div style={{ overflow: 'auto', border: '2px solid var(--rs-ink)', borderRadius: 14, background: '#fffdf5', maxHeight: 500 }}>
        <svg
          width={Math.round(layout.width * zoom)}
          height={Math.round(layout.height * zoom)}
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          style={{ display: 'block', minWidth: '100%' }}
        >
          <defs>
            <marker id="rs-arch-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
            </marker>
            <marker id="rs-arch-arrow-active" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#1a535c" />
            </marker>
          </defs>

          {layout.groupBoxes.map((g) => (
            <g key={g.name}>
              <rect x={g.x} y={g.y} width={g.w} height={g.h} rx={14} ry={14} fill="#faf6ea" stroke="#1e2022" strokeWidth={1.5} strokeDasharray="6 5" opacity={0.9} />
              <text x={g.x + 14} y={g.y + 26} fontSize={14} fontWeight={800} fill="#1a535c">{g.name}</text>
            </g>
          ))}

          {validConnections.map((c, idx) => {
            const src = layout.nodes.get(c.source_component_id)!;
            const dst = layout.nodes.get(c.target_component_id)!;
            const isActive = activeId !== null && (c.source_component_id === activeId || c.target_component_id === activeId);
            const dimmed = activeId !== null && !isActive;
            return (
              <path
                key={`${c.source_component_id}-${c.target_component_id}-${idx}`}
                d={edgePath(src, dst)}
                fill="none"
                stroke={isActive ? '#1a535c' : '#64748b'}
                strokeWidth={isActive ? 2.8 : 1.5}
                opacity={dimmed ? 0.16 : isActive ? 0.95 : 0.55}
                markerEnd={isActive ? 'url(#rs-arch-arrow-active)' : 'url(#rs-arch-arrow)'}
              />
            );
          })}

          {Array.from(layout.nodes.values()).map((n) => {
            const isSel = activeId === n.comp.id;
            const isNeighbor = activeId !== null && neighbors.has(n.comp.id) && !isSel;
            const dimmed = activeId !== null && !neighbors.has(n.comp.id);
            const fileName = n.comp.source_references?.[0]?.path?.split('/').pop() || '';
            const label = n.comp.name.length > 26 ? `${n.comp.name.slice(0, 24)}…` : n.comp.name;
            return (
              <g
                key={n.comp.id}
                role="button"
                tabIndex={0}
                aria-label={n.comp.name}
                aria-pressed={isSel}
                onClick={() => onSelect(isSel ? null : n.comp)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    onSelect(isSel ? null : n.comp);
                  }
                }}
                style={{ cursor: 'pointer' }}
                opacity={dimmed ? 0.28 : 1}
              >
                <rect
                  x={n.x}
                  y={n.y}
                  width={n.w}
                  height={n.h}
                  rx={12}
                  ry={12}
                  fill={isSel ? '#fef3c7' : isNeighbor ? '#e6f4f1' : '#ffffff'}
                  stroke={isSel ? '#d97706' : isNeighbor ? '#1a535c' : '#1e2022'}
                  strokeWidth={isSel ? 3 : isNeighbor ? 2.2 : 1.6}
                />
                <text x={n.cx} y={n.y + (fileName ? 28 : 39)} textAnchor="middle" fontSize={13.5} fontWeight={800} fill="#1e2022">
                  {label}
                </text>
                {fileName && (
                  <text x={n.cx} y={n.y + 49} textAnchor="middle" fontSize={11.5} fontWeight={600} fill="#1a535c" fontFamily="monospace">
                    {fileName}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>

      {activeNode && (
        <div className="card-soft" style={{ marginTop: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
            <strong>{activeNode.name}</strong>
            <span className="mono" style={{ fontSize: '0.8rem', color: 'var(--rs-ink-soft)' }}>
              {activeNode.group || 'Component'}
            </span>
          </div>
          {activeNode.description && <p style={{ margin: "4px 0 10px", fontSize: "0.9rem" }}>{activeNode.description}</p>}
          {activeNode.source_references?.length ? (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
              {activeNode.source_references.slice(0, 4).map((sr, i) => (
                commitSha ? (
                  <a key={i} href={`${ghRepoUrl}/blob/${commitSha}/${sr.path}`} target="_blank" rel="noreferrer" className="badge mono">
                    {sr.path} {sr.validated ? "(validated)" : "(unverified)"} <ExternalLink size={11} />
                  </a>
                ) : (
                  <span key={i} className="badge mono">{sr.path} {sr.validated ? "(validated)" : "(unverified)"}</span>
                )
              ))}
            </div>
          ) : null}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10, fontSize: '0.86rem' }}>
            <div>
              <strong style={{ color: 'var(--rs-teal)' }}>Incoming:</strong>{' '}
              {incomingNames.length ? incomingNames.join(', ') : 'No recorded incoming connections'}
            </div>
            <div>
              <strong style={{ color: 'var(--rs-teal)' }}>Outgoing:</strong>{' '}
              {outgoingNames.length ? outgoingNames.join(', ') : 'No recorded outgoing connections'}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
