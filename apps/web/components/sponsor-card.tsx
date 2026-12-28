import { ArrowUpRight } from "@phosphor-icons/react/ssr";
import { AdLink } from "@/components/ad-link";
import { SponsorLogo } from "@/components/sponsor-logo";
import { DStarAtlas } from "@/components/dstar-atlas";
import { IS_PRIMARY_SITE } from "@/lib/brands";
import type { AdSlotPublic } from "@/lib/types";

export function SponsorCard({ item, variant = "showcase", primary = false, shortCta }: {
  item: AdSlotPublic;
  variant?: "showcase" | "banner" | "inline" | "compact" | "intake";
  primary?: boolean;
  shortCta?: string;
}) {
  const name = item.sponsor_name || item.title;
  const rateTitle = item.title.match(/^(.*?)\s+(\d[\d.–-]*[x×])$/i);
  const action = item.cta_text || "了解详情";
  const shopAction = IS_PRIMARY_SITE && variant === "compact" && item.placement === "shop_submit" && action.startsWith("立即注册");
  const compactAction = shortCta || (shopAction ? "立即注册" : undefined);
  function description() {
    if (!item.description) return null;
    const [lead, ...extra] = item.description.trim().split(/\r?\n/);
    if (variant === "intake" && !shortCta && extra.length > 0) {
      return <p><strong className="sponsor-offer">{lead}</strong>{extra.join("\n")}</p>;
    }
    if (shortCta) return <p title={item.description}>{lead}{extra.length > 0 && <span className="sponsor-extra">{`\n${extra.join("\n")}`}</span>}</p>;
    return <p title={variant === "compact" ? item.description : undefined}>{item.description}</p>;
  }
  return (
    <article className={`sponsor-card sponsor-${variant}${primary ? " sponsor-primary" : ""}`} data-ad-id={item.id} data-sponsor={item.sponsor_name.trim().toLowerCase()}>
      {item.sponsor_name.trim().toLowerCase() === "dstar" && <DStarAtlas />}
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
          {description()}
        </>}
      </div>
      {!IS_PRIMARY_SITE && variant === "showcase" && primary && item.image_url ? <img className="sponsor-watermark" src={item.image_url} alt="" aria-hidden="true" loading="lazy" /> : null}
      {item.link_url && (
        <AdLink kind="ads" id={item.id} href={item.link_url} className="sponsor-cta" ariaLabel={`${action} · ${name}`}>
          {compactAction ? <>
            <span className="sponsor-cta-full">{action}</span>
            <span className="sponsor-cta-short">{compactAction}</span>
          </> : <span>{action}</span>}
          {!item.link_url.startsWith("/") && <ArrowUpRight size={14} weight="bold" aria-hidden />}
        </AdLink>
      )}
    </article>
  );
}
