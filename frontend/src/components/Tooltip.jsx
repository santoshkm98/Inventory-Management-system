import { useEffect, useRef } from "react";

/** One floating tip for anything with a data-tip attribute (used for the collapsed menu labels). */
export default function Tooltip() {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    const onMove = (e) => {
      const target = e.target.closest?.("[data-tip]");
      if (!target) { el.style.opacity = 0; return; }
      el.textContent = target.dataset.tip;
      el.style.opacity = 1;
      const box = el.getBoundingClientRect();
      let x = e.clientX + 14;
      let y = e.clientY + 16;
      if (x + box.width > window.innerWidth - 8) x = e.clientX - box.width - 14;
      if (y + box.height > window.innerHeight - 8) y = e.clientY - box.height - 16;
      el.style.transform = `translate(${x}px, ${y}px)`;
    };
    document.addEventListener("mousemove", onMove);
    return () => document.removeEventListener("mousemove", onMove);
  }, []);
  return <div className="tip" ref={ref} />;
}
