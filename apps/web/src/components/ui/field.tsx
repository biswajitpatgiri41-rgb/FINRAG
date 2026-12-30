import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

interface FieldFrameProps {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}

export function FieldFrame({ id, label, hint, error, children }: FieldFrameProps) {
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
      </label>
      {children}
      {error ? (
        <p className="field__error" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="field__hint">{hint}</p>
      ) : null}
    </div>
  );
}

export function TextField(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`text-field ${props.className ?? ""}`.trim()} />;
}

export function SelectField(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...props} className={`text-field select-field ${props.className ?? ""}`.trim()} />
  );
}
