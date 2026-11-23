import { create } from "zustand";
import { persist } from "zustand/middleware";

interface UiState {
  sidebarCollapsed: boolean;
  toggleSidebar: () => void;
  diffMode: "split" | "unified";
  setDiffMode: (m: "split" | "unified") => void;
}

export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      sidebarCollapsed: false,
      toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
      diffMode: "split",
      setDiffMode: (diffMode) => set({ diffMode }),
    }),
    { name: "codepilot-ui" },
  ),
);
