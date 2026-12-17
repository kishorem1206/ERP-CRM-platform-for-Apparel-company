import axios, { AxiosError } from "axios";
import { parseApiError } from "@/lib/api-error";

// The Platform Owner's API client. Its token is kept under its own key and is
// never sent to company endpoints (and the company token never comes here).
export const PLATFORM_TOKEN_KEY = "platform_token";

const platformApi = axios.create({
  baseURL: "/api/v1/platform",
  headers: { "Content-Type": "application/json" },
});

platformApi.interceptors.request.use((config) => {
  const token = typeof window !== "undefined" ? localStorage.getItem(PLATFORM_TOKEN_KEY) : null;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// No refresh for platform sessions: a 401 means sign in again.
platformApi.interceptors.response.use(
  (res) => res,
  (error: AxiosError) => {
    if (error.response?.status === 401 && typeof window !== "undefined" && !error.config?.url?.startsWith("/auth/login")) {
      localStorage.removeItem(PLATFORM_TOKEN_KEY);
      window.location.href = "/platform/login";
    }
    return Promise.reject(error);
  }
);

// The same reading as the company app: {"error": …} or a field-validation list.
export function platformError(err: unknown, fallback = "Something went wrong."): string {
  return parseApiError(err, fallback);
}

export default platformApi;
