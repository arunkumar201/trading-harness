import { create } from "zustand";

import { rememberFocus } from "../focus-return";

export const useLayoutsDialog = create<{ open: boolean }>()(() => ({ open: false }));

export const openLayouts = () => {
  rememberFocus();
  useLayoutsDialog.setState({ open: true });
};
export const closeLayouts = () => useLayoutsDialog.setState({ open: false });
