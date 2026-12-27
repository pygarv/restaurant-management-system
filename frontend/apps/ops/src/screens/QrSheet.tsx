import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { Printer } from "lucide-react";
import { Async, Button, PageHead } from "@rms/ui";
import { $api } from "../api";

/** One QR per table. The link is on the guest app's own address, so it works on any phone. */
function Code({ url }: { url: string }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let live = true;
    void QRCode.toDataURL(url, { margin: 1, width: 320, errorCorrectionLevel: "M" }).then((s) => live && setSrc(s));
    return () => { live = false; };
  }, [url]);
  return src ? <img src={src} alt={`QR code for ${url}`} width={160} height={160} /> : <span className="qr__blank" />;
}

/**
 * Where the table QR codes point. VITE_GUEST_ORIGIN, set at build time, may be a full address or a
 * path on this site ("/guest"). Otherwise the guest app is this address without the "ops." prefix.
 */
export function guestAppUrl(here: string = window.location.origin): string {
  const configured = import.meta.env.VITE_GUEST_ORIGIN;
  if (!configured) return here.replace("//ops.", "//");
  return new URL(configured, here).href.replace(/\/$/, "");
}

export function QrSheet() {
  const tables = $api.useQuery("get", "/api/v1/tables");
  const guestOrigin = guestAppUrl();
  return (
    <>
      <PageHead title="Table QR codes" sub="Print this page and place one code on each table." actions={<Button icon={Printer} onClick={() => window.print()}>Print</Button>} />
      <Async query={tables} isEmpty={(t) => t.length === 0} emptyTitle="No tables yet" emptyBody="Add tables on the floor first.">
        {(list) => (
          <div className="qr-grid">
            {list.filter((t) => t.active).map((t) => {
              const url = `${guestOrigin}/t/${t.qr_token}`;
              return (
                <figure key={t.id} className="qr">
                  <Code url={url} />
                  <figcaption><strong>Table {t.label ?? t.number}</strong><small className="muted">Scan to order</small></figcaption>
                </figure>
              );
            })}
          </div>
        )}
      </Async>
    </>
  );
}
