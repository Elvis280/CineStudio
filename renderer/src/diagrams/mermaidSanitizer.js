/**
 * Strict Untrusted Mermaid Sanitizer & Parser (Milestone 6).
 * Disables executable directives, click handlers, script tags, external URLs,
 * and unsafe HTML before local diagram rendering or SVG layout.
 */

const BLOCKED_LINE_PATTERNS = [
  /^\s*click\s+/i,
  /^\s*%%\{.*\}%%\s*$/i,
  /^\s*href\s+/i,
  /javascript\s*:/i,
  /vbscript\s*:/i,
  /data\s*:\s*text\/html/i,
  /<\s*script\b/i,
  /<\s*iframe\b/i,
  /<\s*object\b/i,
  /<\s*embed\b/i,
  /on\w+\s*=/i,
];

const EXTERNAL_LINK_RE = /<a\b[^>]*>([\s\S]*?)<\/a>/gi;
const UNSAFE_TAG_RE = /<\/?(?!br\s*\/?>)[a-z][a-z0-9]*\b[^>]*>/gi;

/**
 * Sanitize untrusted Mermaid source and report every stripped construct.
 * @param {string} mermaidSource
 * @returns {{ sanitized: string, removedLines: number, warnings: string[] }}
 */
export function sanitizeMermaidSource(mermaidSource) {
  const warnings = [];
  let removedLines = 0;
  const rawLines = String(mermaidSource || '').replace(/\r\n/g, '\n').split('\n');
  const kept = [];

  for (const line of rawLines) {
    if (BLOCKED_LINE_PATTERNS.some((re) => re.test(line))) {
      removedLines += 1;
      warnings.push(`Blocked unsafe Mermaid directive: ${line.trim().slice(0, 80)}`);
      continue;
    }
    let clean = line.replace(EXTERNAL_LINK_RE, '$1');
    if (clean !== line) {
      warnings.push('Stripped external <a> link from Mermaid label.');
    }
    const stripped = clean.replace(UNSAFE_TAG_RE, '');
    if (stripped !== clean) {
      warnings.push('Stripped unsafe HTML tag from Mermaid label.');
      clean = stripped;
    }
    kept.push(clean);
  }

  return {
    sanitized: kept.join('\n').trim(),
    removedLines,
    warnings,
  };
}

/**
 * Parse a sanitized Mermaid flowchart (TD/TB/LR/RL) into deterministic subgraphs,
 * nodes, and edges. Works offline with zero browser/network dependencies.
 * @param {string} sanitizedSource
 */
export function parseFlowchartGraph(sanitizedSource) {
  const subgraphs = [];
  const nodes = new Map();
  const edges = [];
  let direction = 'TD';
  let currentGroup = null;

  const lines = String(sanitizedSource || '').split('\n');

  for (const raw of lines) {
    const line = raw.trim();
    if (!line || line.startsWith('%%')) continue;

    const dirMatch = line.match(/^(?:flowchart|graph)\s+(TD|TB|LR|RL|BT)\b/i);
    if (dirMatch) {
      direction = dirMatch[1].toUpperCase();
      continue;
    }

    const sgMatch = line.match(/^subgraph\s+([A-Za-z0-9_:-]+)(?:\s*\[\s*"?([^"\]]+)"?\s*\])?/i);
    if (sgMatch) {
      currentGroup = {
        id: sgMatch[1],
        label: (sgMatch[2] || sgMatch[1]).trim(),
        nodeIds: [],
      };
      subgraphs.push(currentGroup);
      continue;
    }

    if (/^end$/i.test(line)) {
      currentGroup = null;
      continue;
    }

    // Edge line: A -->|label| B   or   A -- label --> B   or   A --> B
    const edgeMatch = line.match(
      /^([A-Za-z0-9_:-]+)\s*(?:-->|==>|-.->|--)\s*(?:\|([^|]+)\|)?\s*([A-Za-z0-9_:-]+)(?:\s*;)?$/
    );
    if (edgeMatch) {
      const from = edgeMatch[1];
      const label = (edgeMatch[2] || '').trim();
      const to = edgeMatch[3];
      edges.push({ from, to, label });
      if (!nodes.has(from)) {
        nodes.set(from, { id: from, label: from, subLabel: '', groupId: currentGroup?.id || null });
      }
      if (!nodes.has(to)) {
        nodes.set(to, { id: to, label: to, subLabel: '', groupId: currentGroup?.id || null });
      }
      continue;
    }

    // Node declaration: node_id["Label<br/>[file.py]"] or node_id(Label)
    const nodeMatch = line.match(
      /^([A-Za-z0-9_:-]+)\s*(?:\[\s*"?([^"\]]+)"?\s*\]|\(\s*"?([^")]+)"?\s*\)|\{\s*"?([^"}]+)"?\s*\})/
    );
    if (nodeMatch) {
      const id = nodeMatch[1];
      const rawLabel = (nodeMatch[2] || nodeMatch[3] || nodeMatch[4] || id).trim();
      const parts = rawLabel.split(/<br\s*\/?>/i).map((s) => s.trim()).filter(Boolean);
      const node = {
        id,
        label: parts[0] || id,
        subLabel: parts.slice(1).join(' '),
        groupId: currentGroup?.id || null,
      };
      nodes.set(id, node);
      if (currentGroup && !currentGroup.nodeIds.includes(id)) {
        currentGroup.nodeIds.push(id);
      }
    }
  }

  return {
    direction,
    subgraphs,
    nodes: Array.from(nodes.values()),
    edges,
  };
}
