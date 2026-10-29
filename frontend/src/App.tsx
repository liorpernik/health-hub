import { BrowserRouter, Outlet, Route, Routes } from "react-router";
import BottomNav from "./components/BottomNav";
import RecipesPage from "./pages/RecipesPage";
import TodayPage from "./pages/TodayPage";
import "./App.css";

// Shared frame for every page: the page content, then the tab bar.
function Layout() {
  return (
    <>
      <main>
        <Outlet />
      </main>
      <BottomNav />
    </>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<TodayPage />} />
          <Route path="recipes" element={<RecipesPage />} />        </Route>
      </Routes>
    </BrowserRouter>
  );
}
