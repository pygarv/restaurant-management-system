import { QueryClient } from "@tanstack/react-query";
import { createApi, errorMessage, guestAuth } from "@rms/api";

export const { fetchClient, $api } = createApi({
  getToken: () => guestAuth.get()?.token ?? null,
  onUnauthorized: () => guestAuth.set(null),
});

export const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 3_000 } } });
export { errorMessage };

export function refresh(...paths: string[]) {
  void queryClient.invalidateQueries({
    predicate: (q) => typeof q.queryKey[1] === "string" && paths.some((p) => (q.queryKey[1] as string).startsWith(`/api/v1${p}`)),
  });
}
