import { redirect } from "next/navigation";

// Trends became Research; old links land there.
export default function TrendsPage() {
    redirect("/research");
}
