import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./index.css";
import { Shell } from "./components/Shell";
import { LibraryPage } from "./pages/Library";
import { WatchlistPage } from "./pages/Watchlist";
import { OverviewPage } from "./pages/Overview";
import { InsightsPage } from "./pages/Insights";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<Shell />}>
            <Route index element={<OverviewPage />} />
            <Route path="library" element={<LibraryPage />} />
            <Route path="watchlist" element={<WatchlistPage />} />
            <Route path="insights" element={<InsightsPage />} />
            <Route path="*" element={<LibraryPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
