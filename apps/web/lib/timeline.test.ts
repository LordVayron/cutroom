import { expect, test } from "vitest";
import { fitTimeline, nextVisible, section, splitAt } from "./timeline";

test("splits on source time, retaining edited properties", () => {
  const original = [{ ...section(20, 30), gain: -5 }];
  const split = splitAt(original, 25.1234);
  expect(split.map(r => [r.start, r.end, r.gain])).toEqual([[20,25.123,-5],[25.123,30,-5]]);
  expect(splitAt(original, 20.1)).toEqual(original);
  expect(fitTimeline(split, 25, 28)).toEqual([{ ...section(25,28), gain:-5 }]);
});

test("playback skips adjacent cuts and stops when the tail is removed", () => {
  const rows = [section(1,2), {...section(2,3), skip:true}, {...section(3,4), skip:true},
    section(4,6), {...section(6,7), skip:true}];
  expect(nextVisible(rows, 2.01)).toBe(4);
  expect(nextVisible(rows, 5)).toBe(5);
  expect(nextVisible(rows, 6)).toBeNull();
});
