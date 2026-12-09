"use client";

import { useEffect, useState } from "react";
import { exactTime } from "@/lib/format";
import {
  dayLabel, dayTone, fetchRelayHistory, historyAvailability, incidentDetail, incidentPeriod, incidentTitle, shortDate,
} from "@/lib/relay-history";
import type { RelayHistory } from "@/lib/types";

const DAYS = 30;
const VISIBLE_INCIDENTS = 5;

type State = { status: "loading" } | { status: "error" } | { status: "ready"; history: RelayHistory | null };

export function RelayHistoryPanel({
  stationId,
  probeModel,
  refreshKey = "",
}: {
  stationId: number;
  probeModel: string;
  refreshKey?: string;
}) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setState((current) => (current.status === "ready" ? current : { status: "loading" }));
    fetchRelayHistory(stationId, controller.signal)
      .then((history) => setState({ status: "ready", history }))
      .catch(() => { if (!controller.signal.aborted) setState((current) => (current.status === "ready" ? current : { status: "error" })); });
    return () => controller.abort();
  }, [stationId, attempt, refreshKey]);

  const history = state.status === "ready" ? state.history : null;
  const daily = history?.daily.slice(-DAYS) || [];
  const model = history?.probe_model || probeModel;
  const availability = history ? historyAvailability(daily) : null;
  const selectedIndex = selected ?? daily.length - 1;
  const selectedDay = daily[selectedIndex];
  const incidents = history?.incidents || [];
  const shownIncidents = showAll ? incidents : incidents.slice(0, VISIBLE_INCIDENTS);

  let caption;
  if (state.status === "loading") caption = "正在加载…";
  else if (state.status === "error") caption = <>历史记录加载失败 <button type="button" className="relay-30d-retry" onClick={() => setAttempt((value) => value + 1)}>重试</button></>;
  else if (!history) caption = "暂无历史记录";
  else caption = selectedDay ? dayLabel(selectedDay) : "暂无历史记录";

  return (
    <section className="relay-30d" aria-label="近 30 天健康记录" aria-busy={state.status === "loading"}>
      <div className="relay-30d-heading">
        <h4 className="relay-section-heading">近 30 天</h4>
        {model ? <span className="relay-30d-model mono" title={model}>{model}</span> : null}
        {availability !== null ? <span className="relay-30d-total">可用率 {availability}%</span> : null}
      </div>
      <div className="relay-days" role="group" aria-label="每日可用率，从旧到新">
        {Array.from({ length: DAYS }, (_, index) => {
          const day = daily[index - (DAYS - daily.length)];
          if (!day) return <span key={index} data-tone={state.status === "loading" ? "loading" : "empty"} aria-hidden="true" />;
          const label = dayLabel(day);
          const position = index - (DAYS - daily.length);
          return <button key={day.date} type="button" data-tone={dayTone(day)} aria-label={label} title={label} aria-pressed={position === selectedIndex} onClick={() => setSelected(position)} />;
        })}
      </div>
      <p className="relay-30d-range">
        <span>{daily[0] ? shortDate(daily[0].date) : "较早"}</span>
        <span>{daily.length ? shortDate(daily[daily.length - 1].date) : "今天"}</span>
      </p>
      <p className="relay-30d-caption" aria-live="polite">{caption}</p>
      {history ? (
        incidents.length ? (
          <>
            <ol className="relay-incidents" aria-label="异常事件，从新到旧">
              {shownIncidents.map((incident) => (
                <li key={`${incident.kind}-${incident.started_at}`} data-kind={incident.kind} data-ongoing={incident.ongoing ? "true" : undefined}>
                  <span className="relay-incident-title">{incidentTitle(incident)}</span>
                  <span className="relay-incident-detail">{incidentDetail(incident)}</span>
                  <time dateTime={incident.started_at} title={`${exactTime(incident.started_at)}${incident.ended_at ? ` 至 ${exactTime(incident.ended_at)}` : ""}`}>{incidentPeriod(incident)}</time>
                </li>
              ))}
            </ol>
            {incidents.length > VISIBLE_INCIDENTS ? (
              <button type="button" className="relay-30d-more" aria-expanded={showAll} onClick={() => setShowAll((value) => !value)}>
                {showAll ? "收起" : `全部 ${incidents.length} 条`}
              </button>
            ) : null}
          </>
        ) : <p className="relay-incidents-empty">无中断或连续答错</p>
      ) : null}
    </section>
  );
}
