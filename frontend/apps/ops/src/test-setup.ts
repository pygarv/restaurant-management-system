import "@testing-library/jest-dom/vitest";

// jsdom's AbortSignal is not accepted by Node's Request, so tests drop it.
const NativeRequest = globalThis.Request;
globalThis.Request = class extends NativeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    const { signal: _signal, ...rest } = init ?? {};
    super(input, rest);
  }
} as typeof Request;
