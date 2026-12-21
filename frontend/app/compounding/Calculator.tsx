"use client";
import { useState } from "react";
import { number } from "@/lib/format";

/** An amount grown at a rate for some years, and discounted back to today. */
export default function Calculator() {
  const [inputs, setInputs] = useState({ v: "100", r: "0.09", n: "5" });
  const [v, r, n] = [inputs.v, inputs.r, inputs.n].map((text) => (text.trim() === "" ? NaN : Number(text)));
  const factor = (1 + r) ** n;
  const field = (name: keyof typeof inputs, label: string, mode: "decimal" | "numeric") => (
    <label>
      {label}{" "}
      <input
        name={name}
        value={inputs[name]}
        inputMode={mode}
        onChange={(event) => setInputs({ ...inputs, [name]: event.target.value })}
      />
    </label>
  );
  return (
    <>
      <form className="params" onSubmit={(event) => event.preventDefault()}>
        {field("v", "Amount", "decimal")}
        {field("r", "Rate", "decimal")}
        {field("n", "Years", "numeric")}
      </form>
      <p aria-live="polite">
        {[v, r, n, factor].every(Number.isFinite)
          ? `Grown: ${number(v * factor, 2, false)}. Discounted to today: ${number(v / factor, 2, false)}.`
          : "Enter numbers."}
      </p>
    </>
  );
}
