import type { Metadata } from "next";
import { FactLedger, InfoPage } from "@/components/page-shell";

export const metadata: Metadata = { title: "报价整理方法", description: "了解公开报价如何采集、筛选、统计和更新。", alternates: { canonical: "/methodology" } };

const sections = [
  ["采集范围", "只处理无需登录即可访问的公开商品信息，包括原始标题、公开价格、库存状态、交付描述、来源链接和观测时间。不会采集账号凭据、订单、付款信息或客户数据。"],
  ["当前报价", "公开统计只包含已经确认分类并在当前发布快照中近期成功观测到的报价。来源后续短暂失败时，快照保留窗口内的最近观测仍可能继续展示；过期报价不会进入当前统计。"],
  ["可以直接比较的报价", "只有商品类型、交付方式和实际内容相近的报价，才会放在一起比较。中转、共享池、体验和辅助服务仍可展示，但不会混入标准订阅价格。"],
  ["近期有货观测价", "在满足统计条件的 CNY 报价中取当前最低观测值。报价必须有货、价格不低于 ¥1、可以和同类型商品直接比较，并且没有明显低于同交付方式的常见价格。其他币种保留原币种展示，不参与这项 CNY 统计。"],
  ["常见价格与趋势", "常见价格和趋势当前只聚合同币种的 CNY 报价。趋势按天整理近期有货观测价、常见价格和有货数量，避免把不同币种、商品或店铺的零散记录混成一条价格线。"],
  ["信息覆盖与来源更新", "信息覆盖综合纳入统计的报价占比、独立来源数量和更新时间，只用于说明当前信息是否充足。来源更新状态根据最近成功更新时间和连续失败次数计算，不用于商家信誉或欺诈评分。"],
  ["统计范围", "首页、目录和详情页使用同一批已发布数据。筛选后显示的报价数、可直接比较数、纳入统计数和有货数，都只统计当前筛选结果。"],
  ["纠错与申诉", "用户可通过报价页举报信息错误或不可购买。管理员处理时可发布不含联系方式和私密描述的公开摘要；商家也可提供公开回应。"],
 ] as const;

const shopSignals = [
  ["已收录", "店铺首次进入目录至今的天数。"],
  ["报价存活中位数", "近 90 天出现过的报价，从首次收录到最近一次观测的天数中位数。"],
  ["近 30 天上新 / 下架", "上新是近 30 天首次出现的报价；下架是近 30 天出现过、但不在当前发布数据中的报价。"],
  ["近 30 天调价", "同一报价、同一币种的相邻两次记录价格不同才计一次，只有库存变化不计。平均值按当前公开报价数计算。"],
  ["异常低价占比", "当前可直接比较且有货的报价中，价格低于 ¥1，或不到全站同产品、同交付方式中位价 40% 的比例。与报价页的低价提示使用同一规则。"],
  ["自动发货与质保", "当前公开报价中标明自动发货的比例，以及从标题和描述识别的质保类型分布；未注明的单独计数。"],
  ["纠错记录", "与该店铺报价关联的纠错和不可购买反馈数量，不含收录申请和已驳回的反馈；另列已处理和有商家公开回应的数量。只公开数量，不公开内容或联系方式。"],
] as const;

export default function MethodologyPage() {
  return (
    <InfoPage eyebrow="数据方法" title="报价整理规则" description="说明公开报价的采集、分类、统计和更新方式。实现与测试记录可在开源仓库查看。">
      <FactLedger items={sections} />
      <section id="shop-signals" className="fact-ledger mt-10 scroll-mt-24" aria-labelledby="shop-signals-heading">
        <div className="fact-ledger-row">
          <h2 id="shop-signals-heading">店铺信号</h2>
          <div>
            <p>每项只描述已采集的公开数据并附样本量，不合成总分，不影响排序，也不代表对商家的背书。已隐藏或未通过审核的报价不计入；样本不足时显示“数据不足”。</p>
            <dl className="mt-4 grid gap-3">
              {shopSignals.map(([term, copy]) => (
                <div key={term}>
                  <dt className="font-semibold text-[color:var(--ink)]">{term}</dt>
                  <dd>{copy}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </section>
      <p className="mt-6 rounded-[9px] border border-[color:var(--warning)]/30 bg-[color:var(--warning-soft)] px-4 py-3 text-sm leading-6 text-[color:var(--warning)]">这些规则只用于整理公开信息，不构成商品、商家或交易安全背书。页面展示最近一次采集结果；购买前请回到商品原页面重新确认价格、库存、期限、交付和售后条件。</p>
    </InfoPage>
  );
}
