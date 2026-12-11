import axios, { AxiosError } from "axios";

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

export function platformError(err: unknown, fallback = "Something went wrong."): string {
  const detail = (err as { response?: { data?: { error?: unknown } } })?.response?.data?.error;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
  return fallback;
}

export default platformApi;
