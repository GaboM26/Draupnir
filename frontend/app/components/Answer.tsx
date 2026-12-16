import type { ReactNode } from "react";
import type { ApiState } from "@/lib/useApi";

/** An API answer on a page: `children` once it is in, else that it is loading or why it failed, with a retry. */
export default function Answer<T>({ state, retry, loading, children }: {
  state: ApiState<T>;
  retry: () => void;
  loading: string;
  children: (data: T) => ReactNode;
}) {
  if (state.status === "done") return children(state.data);
  if (state.status === "failed") {
    return (
      <div className="message" role="alert">
        <p>{state.error.message}</p>
        <button type="button" onClick={retry}>
          Try again
        </button>
      </div>
    );
  }
  return (
    <p className="loading" role="status">
      {loading}
    </p>
  );
}
