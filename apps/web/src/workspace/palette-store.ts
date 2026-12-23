import { create } from "zustand";

import { rememberFocus } from "./focus-return";

export const usePalette = create<{ open: boolean }>()(() => ({ open: false }));

export const openPalette = () => {
  rememberFocus();
  usePalette.setState({ open: true });
};
export const closePalette = () => usePalette.setState({ open: false });
