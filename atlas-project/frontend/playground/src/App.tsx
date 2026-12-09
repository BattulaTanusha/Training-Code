import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { routeObjects } from "./router";
import "./production.css";

const router = createBrowserRouter(routeObjects);
const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, retry: (count, error) => !(error instanceof Error && /\(4\d\d\)/.test(error.message)) && count < 2 }, mutations: { retry: false } } });
export default function App() { return <QueryClientProvider client={queryClient}><RouterProvider router={router} /></QueryClientProvider>; }
