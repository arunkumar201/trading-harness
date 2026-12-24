import { create } from "zustand";

import { rememberFocus } from "./focus-return";

/** The windows of the workspace itself. The search box and the layouts have a store of their own. */
export const useDialogs = create<{ open: "customize" | "shortcuts" | null }>()(() => ({
  open: null,
}));

export const openDialog = (open: "customize" | "shortcuts") => {
  rememberFocus();
  useDialogs.setState({ open });
};
export const closeDialog = () => useDialogs.setState({ open: null });
