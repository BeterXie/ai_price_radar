export default function RelaysLoading() {
  return (
    <div role="region" aria-label="正在加载 AI 服务" className="shell py-12" aria-busy="true">
      <p role="status" className="text-sm text-[color:var(--muted)]">
        正在加载 AI 服务…
      </p>
    </div>
  );
}
