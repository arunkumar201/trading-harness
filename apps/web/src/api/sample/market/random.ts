/** Seeded random numbers, so the same seed always gives the same market. */
export interface Random {
  /** From 0 up to, not including, 1. */
  next(): number;
  /** Normal distribution with mean 0 and standard deviation 1. Always uses two draws. */
  gauss(): number;
}

function hash(text: string): number {
  let value = 2_166_136_261;
  for (let i = 0; i < text.length; i++) {
    value = Math.imul(value ^ text.charCodeAt(i), 16_777_619);
  }
  return value >>> 0;
}

/** The parts name the stream: ("seed", "RELIANCE", 20000) never shares numbers with another name. */
export function createRandom(...parts: (string | number)[]): Random {
  let state = hash(parts.join("|"));
  // mulberry32
  const next = () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let mixed = Math.imul(state ^ (state >>> 15), state | 1);
    mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), mixed | 61);
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4_294_967_296;
  };
  const gauss = () => {
    const radius = Math.sqrt(-2 * Math.log(1 - next()));
    return radius * Math.cos(2 * Math.PI * next());
  };
  return { next, gauss };
}
