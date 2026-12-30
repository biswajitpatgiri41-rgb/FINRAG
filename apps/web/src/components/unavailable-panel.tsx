import { CircleHelp } from "lucide-react";

export function UnavailablePanel({
  title,
  description,
  endpoint,
}: {
  title: string;
  description: string;
  endpoint?: string;
}) {
  return (
    <section className="state-panel state-panel--unavailable" aria-labelledby="unavailable-title">
      <span className="state-panel__icon" aria-hidden="true">
        <CircleHelp size={20} strokeWidth={1.8} />
      </span>
      <div>
        <h2 id="unavailable-title">{title}</h2>
        <p>{description}</p>
        {endpoint ? <p className="endpoint-line">{endpoint}</p> : null}
      </div>
    </section>
  );
}
