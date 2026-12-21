/** An equation in movement, as the agent wrote it: one expression in the spec's own
 * symbols. Data only: the expression is read by a math parser, nothing in it runs.
 * Shaped on the server (motion.py); shown by the frame in src/motion-frame/. */

export type MotionSymbol = {
  name: string;
  label: string;
  min: number;
  max: number;
  value: number;
  animate?: boolean; // the one that sweeps while the plot runs
};

export type MotionSpec = {
  title?: string;
  latex?: string;
  expression: string;
  readout?: string;
  variables: MotionSymbol[];
  parameters?: MotionSymbol[];
  constants?: Record<string, number>;
};

/** A phase portrait: a system x' = `dx`, y' = `dy` in the box `x` × `y`, as the agent
 * wrote it. Data only: the expressions are read by a math parser, nothing in them runs.
 * Shaped on the server (motion.py); shown by the frame in src/motion-frame/. */
export type PhaseSpec = {
  kind: "phase";
  title?: string;
  latex?: string; // both rate equations, for display
  x: MotionSymbol; // the start point's x, between its min and max
  y: MotionSymbol;
  dx: string; // dx/dt, in x, y, the parameters and the constants
  dy: string;
  parameters?: MotionSymbol[];
  constants?: Record<string, number>;
};

// what the app and the frame say to each other (postMessage)
export type ToFrame = { source: "r4d-motion"; spec: MotionSpec | PhaseSpec };
export type FromFrame =
  | { source: "r4d-motion"; type: "ready" } // the frame listens
  | { source: "r4d-motion"; type: "height"; px: number };
