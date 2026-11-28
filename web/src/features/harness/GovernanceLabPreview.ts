import { useRef, useState } from "react";

export function useLabPreview<TInput, TResult>(
  request: (input: TInput) => Promise<TResult>,
) {
  const sequence = useRef(0);
  const [result, setResult] = useState<TResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  function reset() {
    sequence.current += 1;
    setLoading(false);
    setError(false);
    setResult(null);
  }
  async function run(input: TInput) {
    reset();
    const id = sequence.current;
    setLoading(true);
    try {
      const next = await request(input);
      if (sequence.current === id) setResult(next);
    } catch {
      if (sequence.current === id) setError(true);
    } finally {
      if (sequence.current === id) setLoading(false);
    }
  }
  return { result, error, loading, run, reset };
}
