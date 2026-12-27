/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Origin of the guest app, used in table QR codes. Optional. */
  readonly VITE_GUEST_ORIGIN?: string;
}
