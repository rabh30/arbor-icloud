import { useMemo, useState } from "react";
import type { Album, Inventory } from "../backend";
import { bytes, num } from "../format";
import { Icon } from "../icons";

type Folder = { name: string; path: string; folders: Folder[]; albums: (Album & { name: string })[] };

function buildTree(albums: Album[]): Folder {
  const root: Folder = { name: "", path: "", folders: [], albums: [] };
  for (const a of albums) {
    const parts = a.path.split("/");
    let node = root;
    for (const part of parts.slice(0, -1)) {
      const path = node.path ? `${node.path}/${part}` : part;
      let next = node.folders.find((f) => f.name === part);
      if (!next) {
        next = { name: part, path, folders: [], albums: [] };
        node.folders.push(next);
      }
      node = next;
    }
    node.albums.push({ ...a, name: parts[parts.length - 1] });
  }
  return root;
}

const albumCount = (f: Folder): number => f.albums.length + f.folders.reduce((n, c) => n + albumCount(c), 0);

export function Albums({ inv }: { inv: Inventory | null }) {
  const albums = inv && inv.last_scan ? inv.albums : null;
  const tree = useMemo(() => (albums ? buildTree(albums) : null), [albums]);
  const [open, setOpen] = useState<Set<string>>(new Set());

  if (!tree) return <div className="empty">No scan yet. Albums appear here after the first library scan.</div>;
  if (!albums!.length) return <div className="empty">This library has no albums of its own.</div>;

  const toggle = (path: string) =>
    setOpen((s) => {
      const n = new Set(s);
      n.has(path) ? n.delete(path) : n.add(path);
      return n;
    });

  const render = (f: Folder, depth: number): React.ReactNode => (
    <>
      {f.folders.map((sub) => (
        <div key={sub.path}>
          <button className="tree-row folder" style={{ paddingLeft: 12 + depth * 22 }} onClick={() => toggle(sub.path)}>
            <span className={open.has(sub.path) ? "chev open" : "chev"}><Icon name="chev" /></span>
            <Icon name="folder" />
            <span className="tree-name">{sub.name}</span>
            <span className="tree-meta">{num(albumCount(sub))} albums</span>
            <span className="tree-size" />
          </button>
          {open.has(sub.path) && render(sub, depth + 1)}
        </div>
      ))}
      {f.albums.map((a) => (
        <div key={a.id} className="tree-row" style={{ paddingLeft: 12 + depth * 22 + 22 }}>
          <Icon name="stack" />
          <span className="tree-name">{a.name}</span>
          <span className="tree-meta num">{num(a.items)} items</span>
          <span className="tree-size num">{bytes(a.bytes)}</span>
        </div>
      ))}
    </>
  );

  return (
    <div className="stack">
      <p className="hint">
        {num(albums!.length)} albums, organised the way they are in iCloud. Sizes count every part of each item (original,
        Live Photo video, edits). An item can be in several albums.
      </p>
      <section className="card tree">{render(tree, 0)}</section>
    </div>
  );
}
