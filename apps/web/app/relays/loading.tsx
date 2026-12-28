export default function Loading() {
  return <main id="main-content" className="shell brand-relay-page" aria-busy="true">
    <div className="content-stage py-6">
      <h1 className="text-2xl font-semibold">AI 服务</h1>
      <p className="mt-2 text-sm text-[color:var(--muted)]" role="status">正在加载…</p>
      <div className="mt-6 space-y-4" aria-hidden="true">
        {[0, 1, 2].map(index => <div key={index} className="h-40 rounded-xl border border-[color:var(--line)] bg-[color:var(--panel)]" />)}
      </div>
    </div>
  </main>;
}
