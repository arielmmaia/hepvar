"use client";
import { useEffect, useRef, useState } from "react";

export function StructureViewer({ pdbUrl, position, refAa, altAa }: {
  pdbUrl: string | null | undefined;
  position?: number | null;
  refAa?: string | null;
  altAa?: string | null;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!pdbUrl || !ref.current) return;
    let viewer: any = null;
    let cancelled = false;
    setFailed(false);

    (async () => {
      const mod: any = await import("3dmol/build/3Dmol.js");
      const $3Dmol = mod.default ?? mod;
      const response = await fetch(pdbUrl);
      if (!response.ok) throw new Error(`AlphaFold DB returned ${response.status}`);
      const data = await response.text();
      if (cancelled || !ref.current) return;
      viewer = $3Dmol.createViewer(ref.current, {
        backgroundColor: "0xfbf9f4",
      });
      viewer.addModel(data, "pdb");
      viewer.setStyle({}, { cartoon: { color: "spectrum" } });
      if (position) {
        viewer.setStyle({ resi: position }, { stick: { colorscheme: "redCarbon" }, cartoon: { color: "spectrum" } });
        viewer.addLabel(`${refAa ?? "?"}→${altAa ?? "?"} @${position}`, {
          position: { resi: position }, backgroundColor: "0x5E1A1A",
          backgroundOpacity: 0.85, fontColor: "white", fontSize: 11,
        });
        viewer.zoomTo({ resi: position });
      } else {
        viewer.zoomTo();
      }
      viewer.render();
    })().catch(() => { if (!cancelled) setFailed(true); });

    return () => {
      cancelled = true;
      try { viewer?.clear(); } catch { /* noop */ }
    };
  }, [pdbUrl, position, refAa, altAa]);

  if (!pdbUrl || failed) {
    return (
      <div className="h-[280px] rounded-xl border-2 border-dashed hairline flex items-center justify-center text-muted text-sm italic serif-italic">
        {failed ? "The AlphaFold structure could not be loaded." : "AlphaFold has no structure for this protein."}
      </div>
    );
  }

  return (
    <div className="relative h-[320px] rounded-xl border hairline overflow-hidden bg-bg">
      <div ref={ref} className="absolute inset-0" />
      <div className="absolute bottom-2 right-2 font-mono text-[10px] text-muted ">
        AlphaFold prediction, normal protein
      </div>
    </div>
  );
}
