import { useQuery } from "@tanstack/react-query";

import { fetchCollectorStatus } from "../api/status";

/** The collector's readiness for the footer: undefined while the first check runs. */
export function useCollectorStatus() {
  return useQuery({
    queryKey: ["collector-status"],
    queryFn: ({ signal }) => fetchCollectorStatus(signal),
    refetchInterval: 60_000,
    retry: false,
  });
}
