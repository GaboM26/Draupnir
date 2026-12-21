import Link from "next/link";
import "./styles/globals.css";
import SiteHeader from "./components/SiteHeader";

export { metadata } from "@/lib/metadata";

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <SiteHeader />
        <main>{children}</main>
        <footer>
          <p>Figures from SEC EDGAR filings; prices and estimates from Yahoo Finance. Not investment advice.</p>
          <p>
            <Link href="/data-manual">Data manual</Link> · <Link href="/compounding">Compounding and discounting</Link>
          </p>
        </footer>
      </body>
    </html>
  );
}
