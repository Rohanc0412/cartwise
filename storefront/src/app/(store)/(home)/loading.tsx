import { HomeView, RailSkeleton, TilesSkeleton } from "./home-view";

export default function Loading() {
  return <HomeView tiles={<TilesSkeleton />} topRated={<RailSkeleton />} />;
}
