import { create } from "zustand";

import { rememberFocus } from "./focus-return";

export const usePalette = create<{
  open: boolean;
  /** How often it was opened, so that each time starts with an empty box. */
  opened: number;
}>()(() => ({ open: false, opened: 0 }));

export const openPalette = () => {
  rememberFocus();
  usePalette.setState(({ opened }) => ({ open: true, opened: opened + 1 }));
};
export const closePalette = () => usePalette.setState({ open: false });
