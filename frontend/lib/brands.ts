import type { BrandId } from "@/components/ds/icons";

// Decision D2: there is no brand entity in the backend, so the four brands map to destination ids here.
// Ids are the live `destinations.id` values (YouTube first, then Instagram). A new account must be added by hand.
export const BRAND_DESTINATIONS: Record<BrandId, string[]> = {
  gg: ["7c0e54fc-bce4-4641-98f1-dbbd1f5ab284", "a8e6ec78-e492-40a6-bd18-1ab809e394df"],
  ok: ["e7b0debe-539c-4ac3-8c5a-7333ad2a95a5", "0d41fcd0-e50f-4d5f-9019-4810453203cf"],
  ta: ["152f3578-f947-4efd-9d77-401d473788a4", "66628039-e95f-4104-8df1-d9fa528a7846"],
  cc: ["9e999cad-d3a7-4bf3-b8e8-fed3ed9fa47b"],
};

export type BrandScope = BrandId | "all";

/** True when a destination belongs to the selected scope. Unmapped destinations only show under "All brands". */
export const inScope = (scope: BrandScope, destinationId: string) => scope === "all" || BRAND_DESTINATIONS[scope].includes(destinationId);
