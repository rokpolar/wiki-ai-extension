import { describe, expect, it } from "vitest";
import { matchesFilters, sortItems } from "./filtering.js";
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

const configFields=["CPU 높이","GPU 크기","GPU 슬롯","GPU 배플","케이스 구성"];
const mesh={title:"SSUPD Meshlicious",num:{"CPU 높이":73,"GPU 크기":336},configurations:[
  {num:{"CPU 높이":73,"GPU 크기":332,"GPU 슬롯":3},tags:{"GPU 배플":["미포함"]}},
  {num:{"CPU 높이":53,"GPU 크기":336,"GPU 슬롯":4},tags:{"GPU 배플":["미포함"]}}
]};
describe("public case configuration regressions",()=>{
  it("rejects maxima taken from different Meshlicious modes",()=>{
    expect(matchesFilters(mesh,{}, {"CPU 높이":{min:70},"GPU 크기":{min:335}},[],configFields)).toBe(false);
    expect(matchesFilters(mesh,{}, {"CPU 높이":{min:70},"GPU 크기":{min:330}},[],configFields)).toBe(true);
    expect(matchesFilters(mesh,{}, {"CPU 높이":{min:50},"GPU 크기":{min:335}},[],configFields)).toBe(true);
    expect(matchesFilters(mesh,{}, {"CPU 높이":{min:70},"GPU 슬롯":{min:4}},[],configFields)).toBe(false);
  });
  it("keeps the GPU baffle condition and rejects an unconfirmed state",()=>{
    expect(matchesFilters(mesh,{"GPU 배플":["포함"]},{"GPU 크기":{min:330}},[],configFields)).toBe(false);
    expect(matchesFilters(mesh,{"GPU 배플":["미포함"]},{"GPU 크기":{min:330}},[],configFields)).toBe(true);
  });
  it("does not use the LP-P6 model name as a length",()=>{
    const lp={title:"LAOPENG LP-P6",configurations:[{num:{"CPU 높이":82},tags:{}}]};
    expect(matchesFilters(lp,{}, {"GPU 크기":{min:1}},[],configFields)).toBe(false);
  });
});


describe("typed numeric sorting", () => {
  it("sorts known lengths first and never substitutes the LP-P6 model number", () => {
    const items = [{title:"LAOPENG LP-P6",num:{}}, {title:"DAN C4-SFX",num:{"GPU 크기":336}}, {title:"Short",num:{"GPU 크기":200}}];
    expect(sortItems(items,"GPU 크기").map(x=>x.title)).toEqual(["DAN C4-SFX","Short","LAOPENG LP-P6"]);
  });
  it("does not compare another currency in a USD price column", () => {
    const usd="price:출시가격:USD:launch", krw="price:출시가격:KRW:launch";
    const items=[{title:"KRW",num:{[krw]:599000}}, {title:"USD",num:{[usd]:449}}];
    expect(sortItems(items,usd).map(x=>x.title)).toEqual(["USD","KRW"]);
    expect(matchesFilters(items[0],{}, {[usd]:{min:1}})).toBe(false);
  });
});
