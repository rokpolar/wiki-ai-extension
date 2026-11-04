import { describe, expect, it } from "vitest";
import { matchesFilters } from "./filtering.js";
const fields=["용량","동작 클럭","램 타이밍","동작 전압"];
const row=(capacity,speed,timing)=>({values:{"용량":[capacity],"동작 클럭":[speed]},tags:{"용량":[String(capacity)],"동작 클럭":[String(speed)],"램 타이밍":[timing]}});
const item={values:{"용량":[16,32],"동작 클럭":[5600,6000]},tags:{"용량":["16","32"],"동작 클럭":["5600","6000"],"램 타이밍":["CL30","CL36"],"제조사":["Example"]},skus:[row(16,6000,"CL30"),row(32,5600,"CL36")]};
describe("memory SKU matching",()=>{
  it("matches an exact supported speed and a real SKU tuple",()=>{
    expect(matchesFilters(item,{"동작 클럭":["6000"]},{},fields)).toBe(true);
    expect(matchesFilters(item,{"용량":["16"],"동작 클럭":["6000"],"램 타이밍":["CL30"]},{},fields)).toBe(true);
  });
  it("rejects a cross product between different SKUs",()=>{
    expect(matchesFilters(item,{"용량":["32"],"동작 클럭":["6000"]},{},fields)).toBe(false);
    expect(matchesFilters(item,{"동작 클럭":["6000"],"램 타이밍":["CL36"]},{},fields)).toBe(false);
    const beast={
      values:{"용량":[32,64],"동작 클럭":[5600,6000]},
      tags:{"용량":["32","64"],"동작 클럭":["5600","6000"],"램 타이밍":["CL30","CL40"]},
      skus:[row(32,6000,"CL30"),row(64,5600,"CL40")],
    };
    expect(matchesFilters(beast,{"용량":["64"],"동작 클럭":["6000"]},{},fields)).toBe(false);
    expect(matchesFilters(beast,{"용량":["32"],"동작 클럭":["6000"],"램 타이밍":["CL30"]},{},fields)).toBe(true);
    expect(matchesFilters({...beast,skus:[]},{"용량":["64"],"동작 클럭":["6000"]},{},fields)).toBe(false);
  });
  it("applies range filters to actual values without inventing intermediate speeds",()=>{
    expect(matchesFilters(item,{}, {"동작 클럭":{min:5700,max:5900}},fields)).toBe(false);
    expect(matchesFilters(item,{"용량":["32"]},{"동작 클럭":{min:5900}},fields)).toBe(false);
    expect(matchesFilters(item,{"용량":["16"]},{"동작 클럭":{min:5900}},fields)).toBe(true);
  });
  it("allows one legacy constraint but excludes unverified multi-value combinations",()=>{
    const legacy={...item,skus:[]};
    expect(matchesFilters(legacy,{"동작 클럭":["6000"]},{},fields)).toBe(true);
    expect(matchesFilters(legacy,{"용량":["32"],"동작 클럭":["6000"]},{},fields)).toBe(false);
    expect(matchesFilters({...row(32,6000,"CL30"),skus:[]},{"용량":["32"],"동작 클럭":["6000"]},{},fields)).toBe(true);
  });
  it("intersects an exact speed and a saved range on the same operating value",()=>{
    const multiple={...item,skus:[{tags:{"동작 클럭":["4800","6000"]},values:{"동작 클럭":[4800,6000]}}]};
    expect(matchesFilters(multiple,{"동작 클럭":["6000"]},{"동작 클럭":{max:5000}},fields)).toBe(false);
  });
  it("keeps ordinary tag and range semantics outside RAM",()=>{
    expect(matchesFilters({tags:{type:["ITX"]},num:{volume:10}},{type:["ITX"]},{volume:{max:12}})).toBe(true);
    expect(matchesFilters(item,{"제조사":["Other"],"동작 클럭":["6000"]},{},fields)).toBe(false);
  });
  it("does not use aggregate fields to fill a missing fact in a SKU",()=>{
    expect(matchesFilters({...item,skus:[row(16,6000,"CL30"),{tags:{"동작 클럭":["5600"]},values:{"동작 클럭":[5600]}}]},{"용량":["32"],"동작 클럭":["5600"]},{},fields)).toBe(false);
  });
});

describe("configuration matching", () => {
  const conditional = {configurations: [
    {name: "3 slots", num: {cpu: 73, gpu: 332, thickness: 60}},
    {name: "4 slots", num: {cpu: 53, gpu: 336, thickness: 80}}
  ]};
  const configFields = ["cpu", "gpu", "thickness"];
  it("matches all conditions in the same physical configuration", () => {
    expect(matchesFilters(conditional, {}, {cpu: {min: 70}, gpu: {min: 335}}, [], configFields)).toBe(false);
    expect(matchesFilters(conditional, {}, {cpu: {min: 50}, gpu: {min: 335}, thickness: {min: 75}}, [], configFields)).toBe(true);
  });
  it("does not fill a missing conditional fact from an aggregate", () => {
    expect(matchesFilters({num: {cpu: 73}, configurations: [{num: {gpu: 336}}]}, {}, {cpu: {min: 70}, gpu: {min: 335}}, [], configFields)).toBe(false);
  });
  it("allows an unambiguous legacy scalar", () => {
    expect(matchesFilters({num: {cpu: 73}}, {}, {cpu: {min: 70}}, [], configFields)).toBe(true);
  });
});
