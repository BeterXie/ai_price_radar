import Link from "next/link";
import { ArrowUpRight, CaretRight } from "@phosphor-icons/react/ssr";
import { AdLink } from "@/components/ad-link";
import { SponsorLogo } from "@/components/sponsor-logo";
import { getAdSlots } from "@/lib/api";

// The artwork is tied to the uploaded mark, independently of its current slot.
function PartnerMotif({ logo }: { logo: string }) {
  switch (logo) {
    case "sidrune":
      return <svg className="relay-logo-orbit" viewBox="-72 -72 144 144" fill="none" aria-hidden>
        <circle r="40" stroke="currentColor" opacity=".44" />
        <circle r="54" stroke="currentColor" opacity=".2" strokeDasharray="1 4" />
        <g className="relay-orbit-light">
          <path d="M-50 20A54 54 0 0 1 44-31Q14-61-25-35Q-47-20-50 20ZM50-20A54 54 0 0 1-44 31Q-14 61 25 35Q47 20 50-20Z" fill="currentColor" opacity=".52" />
          <path d="M0-10Q1-1 10 0Q1 1 0 10Q-1 1-10 0Q-1-1 0-10Z" transform="translate(33 -42)" fill="currentColor" />
          <path d="M0-7Q1-1 7 0Q1 1 0 7Q-1 1-7 0Q-1-1 0-7Z" transform="translate(-33 42)" fill="currentColor" />
          <circle cx="-36" cy="-17" r="2.4" fill="currentColor" />
          <circle cx="36" cy="17" r="2.4" fill="currentColor" />
        </g>
      </svg>;
    case "auto-code":
      return <svg className="relay-motif" viewBox="0 0 240 120" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden>
        <path d="M0 46h53l23-23h78l15-15h71M0 54h68l20-20h152M24 62h216M0 71h60l17 17h93l15 15h55M0 81h47l25 25h62l14 14" />
        <g fill="currentColor" stroke="none" className="relay-motif-detail">
          <circle cx="76" cy="23" r="4" /><circle cx="60" cy="71" r="4" /><circle cx="185" cy="103" r="4" />
          <path d="M32 22h7v7h-7zM44 34h5v5h-5zM86 98h6v6h-6zM192 14h6v6h-6z" />
        </g>
      </svg>;
    case "digitalcats":
      return <svg className="relay-motif" viewBox="0 0 240 120" fill="currentColor" shapeRendering="crispEdges" aria-hidden>
        <path d="M36 55v-8h8v-8h8v8h8v8h-8v8h-8v-8zM188 15v-5h5V5h5v5h5v5h-5v5h-5v-5zM97 103h6v6h-6zM211 79h10v10h-10zM20 73h5v5h-5z" />
        <g className="relay-motif-detail" fill="#f16c9b">
          <path d="M72 22h6v-6h12v6h6v-6h12v6h6v12h-6v6h-6v6h-6v6h-6v-6h-6v-6h-6v-6h-6z" />
          <path d="M51 78h5v-5h10v5h5v-5h10v5h5v10h-5v5h-5v5h-5v5h-5v-5h-5v-5h-5v-5h-5z" />
        </g>
      </svg>;
    case "dstar":
      return <svg className="relay-motif" viewBox="0 0 240 120" fill="currentColor" aria-hidden>
        <path d="M8 26l54 36 39-37 65 66 64-60M32 106l30-44 53 24 51 5 36 26" stroke="currentColor" fill="none" />
        <circle cx="62" cy="62" r="3" /><circle cx="115" cy="86" r="3" /><circle cx="230" cy="31" r="3" />
        <path className="relay-motif-detail" d="m101 7 5 13 13 5-13 5-5 13-5-13-13-5 13-5zM166 77l4 10 10 4-10 4-4 10-4-10-10-4 10-4zM32 96l3 7 7 3-7 3-3 7-3-7-7-3 7-3Z" />
      </svg>;
    case "sglbl":
      return <span className="relay-prism" aria-hidden />;
    case "llmport":
      return <svg className="relay-motif" viewBox="0 0 270 100" fill="none" stroke="currentColor" strokeLinecap="round" aria-hidden>
        <path d="M0 10C55 15 79 108 136 81S181-4 236 4S283 104 210 91S100-7 56 34S70 124 142 64" strokeWidth="2" />
        <path d="M7 21C52 25 75 111 137 91S190-2 234 15S260 101 198 76S99-18 46 26S72 133 139 74" strokeWidth="1.5" />
        <path d="M8 2C54 5 88 98 133 71S185-25 249-2M212 99C158 85 103 7 63 42S91 106 129 61" strokeWidth="4" />
        <g className="relay-motif-detail" stroke="#00c8b9" strokeWidth="7">
          <path d="M55 35C46 44 40 57 46 70M139 80C166 65 170 43 187 21" />
          <circle cx="88" cy="70" r="3" fill="#008cf6" stroke="white" strokeWidth="2" />
        </g>
      </svg>;
    default:
      return null;
  }
}

export async function RelaySponsorBoard({ advertiseEnabled = false }: { advertiseEnabled?: boolean } = {}) {
  const { items } = await getAdSlots("relay_hub", 6);
  if (!items.length) return null;
  return (
    <section className="relay-sponsor-board mb-6" aria-labelledby="relay-sponsor-title" data-placement="relay_hub">
      <header className="relay-sponsor-heading">
        <h2 id="relay-sponsor-title">中转站赞助</h2>
        <p>按赞助位次展示，与检测结果无关</p>
        {advertiseEnabled && <Link href="/advertise">赞助合作<CaretRight size={14} aria-hidden /></Link>}
      </header>
      <div className="relay-sponsor-grid">
        {items.map((item, index) => {
          const name = item.sponsor_name || item.title;
          const cta = item.cta_text || "了解详情";
          const logo = item.image_url?.split(/[?#]/)[0].split("/").pop()?.split(".")[0] || "";
          return (
            <article
              key={item.id}
              className="relay-partner-card"
              data-tier={index === 0 ? "lead" : "row"}
              data-ad-id={item.id}
              data-sponsor={item.sponsor_name.trim().toLowerCase()}
              data-logo={logo}
              aria-labelledby={`relay-sponsor-${item.id}`}
            >
              {logo !== "sidrune" && <PartnerMotif logo={logo} />}
              <div className="relay-partner-identity">
                <span className="relay-partner-mark">
                  {logo === "sidrune" && <PartnerMotif logo={logo} />}
                  <SponsorLogo src={item.image_url} name={name} />
                </span>
                <AdLink kind="ads" id={item.id} href={item.link_url} className="relay-partner-name">
                  {name}
                </AdLink>
                <span className="relay-partner-disclosure">赞助</span>
              </div>
              <div className="relay-partner-copy">
                <h3 id={`relay-sponsor-${item.id}`}>
                  <AdLink kind="ads" id={item.id} href={item.link_url}>{item.title}</AdLink>
                </h3>
                {item.description ? <p>{item.description.trim()
                  .split(/\r?\n/).map((line, i) => <span key={i}>{i ? " " : ""}{line}</span>)}</p> : null}
              </div>
              {item.link_url && (
                <AdLink kind="ads" id={item.id} href={item.link_url} className="relay-partner-action" ariaLabel={`${cta} · ${name}`}>
                  {cta}{!item.link_url.startsWith("/") && <ArrowUpRight size={15} weight="bold" aria-hidden />}
                </AdLink>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
