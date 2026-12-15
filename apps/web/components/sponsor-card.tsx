import { AdLink } from "@/components/ad-link";
import { SponsorLogo } from "@/components/sponsor-logo";
import type { AdSlotPublic } from "@/lib/types";

export function SponsorCard({ item, variant = "showcase", primary = false, shortCta }: {
  item: AdSlotPublic;
  variant?: "showcase" | "banner" | "inline" | "compact" | "intake";
  primary?: boolean;
  shortCta?: string;
}) {
  const name = item.sponsor_name || item.title;
  const rateTitle = item.title.match(/^(.*?)\s+(\d[\d.–-]*[x×])$/i);
  const [lead, ...extra] = shortCta ? (item.description || "").trim().split(/\r?\n/) : [];
  return (
    <article className={`sponsor-card sponsor-${variant}${primary ? " sponsor-primary" : ""}`} data-ad-id={item.id} data-sponsor={item.sponsor_name.trim().toLowerCase()}>
      <div className="sponsor-identity">
        <SponsorLogo src={item.image_url} name={name} />
        <AdLink kind="ads" id={item.id} href={item.link_url} className="sponsor-name">{name}</AdLink>
        <span className="sponsor-disclosure">赞助</span>
      </div>
      <div className="sponsor-copy">
        {variant === "inline" ? <p title={item.title}>{item.title}</p> : <>
          <h3><AdLink kind="ads" id={item.id} href={item.link_url}>{rateTitle ? <>
            {shortCta ? <span className="sponsor-title-text">{rateTitle[1]}</span> : rateTitle[1]}{" "}
            <span className="sponsor-rate">{rateTitle[2]}</span>
          </> : item.title}</AdLink></h3>
          {item.description ? <p title={variant === "compact" || shortCta ? item.description : undefined}>
            {shortCta ? <>{lead}{extra.length > 0 && <span className="sponsor-extra">{`\n${extra.join("\n")}`}</span>}</> : item.description}
          </p> : null}
        </>}
      </div>
      {variant === "showcase" && primary && item.image_url ? <img className="sponsor-watermark" src={item.image_url} alt="" aria-hidden="true" loading="lazy" /> : null}
      <AdLink kind="ads" id={item.id} href={item.link_url} className="sponsor-cta" ariaLabel={`${item.cta_text || "了解详情"} · ${name}`}>
        {shortCta ? <>
          <span className="sponsor-cta-full">{item.cta_text || "了解详情"}</span>
          <span className="sponsor-cta-short">{shortCta}</span>
        </> : item.cta_text || "了解详情"}<span aria-hidden="true">↗</span>
      </AdLink>
    </article>
  );
}
