import { useEffect, useRef, useState } from "react";
import type { FromFrame, MotionSpec, PhaseSpec } from "../lib/motion";

/**
 * An equation in movement, drawn in a sandboxed frame: the frame runs scripts and has
 * no origin, so it has no storage and nothing of the app; its page allows it to load
 * only its own scripts, styles and fonts. It is told the spec once it listens, and
 * says how tall it is so the frame fits what it shows.
 */
export default function EquationMotion({ spec }: { spec: MotionSpec | PhaseSpec }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [listening, setListening] = useState(false);
  const [height, setHeight] = useState<number | null>(null);

  useEffect(() => {
    const heard = (event: MessageEvent<FromFrame>) => {
      if (event.source !== frame.current?.contentWindow) return; // only our frame
      if (event.data?.source !== "r4d-motion") return;
      if (event.data.type === "ready") setListening(true);
      if (event.data.type === "height") setHeight(event.data.px);
    };
    window.addEventListener("message", heard);
    return () => window.removeEventListener("message", heard);
  }, []);

  useEffect(() => {
    if (!listening) return;
    frame.current?.contentWindow?.postMessage({ source: "r4d-motion", spec }, "*");
  }, [spec, listening]);

  return (
    <iframe
      ref={frame}
      className="motion-frame"
      src={`${import.meta.env.BASE_URL}motion.html`}
      sandbox="allow-scripts"
      title={spec.title || ("kind" in spec ? "Phase portrait" : "The equation in movement")}
      style={height === null ? undefined : { height: height + 2 }}
    />
  );
}
