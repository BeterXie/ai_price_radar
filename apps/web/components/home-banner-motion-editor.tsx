"use client";

import { useState } from "react";
import { HomeBanner } from "@/components/home-banner";
import { DEFAULT_BANNER_MOTION, bannerStatus } from "@/lib/home-banner";
import type { HomeBannerAdminList, HomeBannerMotion } from "@/lib/types";

function Timing({ label, value, min, max, step, onChange }: {
  label: string; value: number; min: number; max: number; step: number; onChange: (ms: number) => void;
}) {
  return (
    <label className="banner-timing">
      <span>{label}</span><span>{value / 1000} 秒</span>
      <input type="range" min={min} max={max} step={step} value={value} aria-label={label}
        aria-valuetext={`${value / 1000} 秒`} onChange={event => onChange(event.target.valueAsNumber)} />
    </label>
  );
}

const heights = { compact: "紧凑", standard: "标准", tall: "宽松" };

export function HomeBannerMotionEditor({ data, adsEnabled, motion, busy, dirty, onChange, onSave }: {
  data: HomeBannerAdminList; adsEnabled: boolean; motion: HomeBannerMotion; busy: boolean; dirty: boolean;
  onChange: (motion: HomeBannerMotion) => void; onSave: () => void;
}) {
  const [preview, setPreview] = useState(false);
  const items = data.items.filter(item => bannerStatus(item, true, adsEnabled) === "展示中");
  const change = (patch: Partial<HomeBannerMotion>) => onChange({ ...motion, ...patch });
  return (
    <details className="banner-motion" onToggle={event => { if (!event.currentTarget.open) setPreview(false); }}>
      <summary>播放与动效
        <span>{dirty && <strong>未保存 · </strong>}每张 {motion.interval_ms / 1000} 秒 · {motion.shrink_enabled
          ? `首张 ${motion.shrink_delay_ms / 1000} 秒后缩至${heights[motion.settled_height]}` : "保持原高"}</span>
      </summary>
      <div className="banner-motion-fields">
        <fieldset disabled={busy}>
          <legend>轮播切换</legend>
          <Timing label="自动切换间隔" min={2000} max={60000} step={500} value={motion.interval_ms} onChange={interval_ms => change({ interval_ms })} />
          <Timing label="淡入淡出用时" min={0} max={1500} step={10} value={motion.transition_ms} onChange={transition_ms => change({ transition_ms })} />
        </fieldset>
        <fieldset disabled={busy}>
          <legend><label className="banner-master-switch"><input type="checkbox" role="switch" checked={motion.shrink_enabled}
            disabled={busy} onChange={event => change({ shrink_enabled: event.target.checked })} />首张停留后缩小</label>
            <span className="banner-editor-hint">仅桌面首次展示</span></legend>
          {motion.shrink_enabled ? <>
            <Timing label="首张原高停留" min={0} max={30000} step={500} value={motion.shrink_delay_ms} onChange={shrink_delay_ms => change({ shrink_delay_ms })} />
            <Timing label="缩小用时" min={100} max={10000} step={100} value={motion.shrink_duration_ms} onChange={shrink_duration_ms => change({ shrink_duration_ms })} />
            <div className="banner-height"><span>收起高度</span>
              <div className="segments" role="group" aria-label="收起高度">
                {(Object.keys(heights) as HomeBannerMotion["settled_height"][]).map(key =>
                  <button key={key} type="button" aria-pressed={motion.settled_height === key} onClick={() => change({ settled_height: key })}>{heights[key]}</button>)}
              </div>
            </div>
          </> : <p className="banner-editor-hint">图片和视频保持 16∶9</p>}
        </fieldset>
      </div>
      <div className="banner-motion-actions">
        <button type="button" className="button-secondary" disabled={!items.length} aria-expanded={preview}
          onClick={() => setPreview(!preview)}>{preview ? "结束试播" : "试播动效"}</button>
        <button type="button" disabled={busy} onClick={() => onChange(DEFAULT_BANNER_MOTION)}>恢复默认</button>
        {dirty && <button type="button" disabled={busy} onClick={() => onChange(data.motion)}>撤销</button>}
        <button type="button" className="button-primary" disabled={busy || !dirty} onClick={onSave}>保存动效</button>
      </div>
      {preview && items.length > 0 && <div className="banner-motion-preview" role="region" aria-label="轮播动效试播">
        <HomeBanner preview="playback" data={{ enabled: true, autoplay: true, motion, items }} />
      </div>}
    </details>
  );
}
