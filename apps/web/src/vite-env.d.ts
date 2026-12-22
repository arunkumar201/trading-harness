/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_DATA_SOURCE?: string;
  /** Milliseconds between sample price changes. Only for measuring speed. */
  readonly VITE_SAMPLE_TICK_MS?: string;
}
