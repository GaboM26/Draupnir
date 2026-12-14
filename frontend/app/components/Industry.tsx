import { titleCase } from "@/lib/format";
import type { Company } from "@/lib/types";

/** The company's sector and SEC industry, under its name. */
export default function Industry({ company }: { company: Company }) {
  if (!company.sector && !company.sic_description) return null;
  return (
    <p className="industry">
      {company.sector ?? "Sector not classified"}
      {company.sic_description && ` · ${titleCase(company.sic_description)}`}
      {company.sic != null && <small> (SIC {company.sic})</small>}
    </p>
  );
}
