"use client";
import { createContext, useContext } from "react";

/** Shell overlays a page can open (the New post button uses the same dialog as the sidebar's Create). */
export const ShellUi = createContext<{ openCreate: () => void }>({ openCreate: () => {} });
export const useShellUi = () => useContext(ShellUi);
