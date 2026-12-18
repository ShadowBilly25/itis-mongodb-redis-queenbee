// Run with: mongosh "mongodb://127.0.0.1:27017/queenbee" --file scripts/measure_indexes.js
const source = db.getSiblingDB("queenbee");
const scratch = source.getCollection(`measures_index_bench_${Date.now()}`);
const hiveId = "RU-0001";

function findStages(node, result = []) {
  if (node && typeof node === "object") {
    if (node.stage) result.push(node.stage);
    for (const value of Object.values(node)) findStages(value, result);
  }
  return result;
}

function findField(node, name) {
  if (node && typeof node === "object") {
    if (Object.prototype.hasOwnProperty.call(node, name)) return node[name];
    for (const value of Object.values(node)) {
      const found = findField(value, name);
      if (found !== undefined) return found;
    }
  }
  return undefined;
}

function planSummary(plan) {
  const winningPlan = findField(plan, "winningPlan");
  return {
    winningPlanStages: findStages(winningPlan),
    indexName: findField(winningPlan, "indexName") || null,
    totalDocsExamined: findField(plan, "totalDocsExamined"),
    totalKeysExamined: findField(plan, "totalKeysExamined"),
    executionTimeMillis: findField(plan, "executionTimeMillis")
  };
}

function measure(collection) {
  const plan = collection.find({ ruche_id: hiveId })
    .sort({ date: -1 }).limit(100).explain("executionStats");
  return {
    stages: findStages(plan.queryPlanner.winningPlan),
    nReturned: plan.executionStats.nReturned,
    totalDocsExamined: plan.executionStats.totalDocsExamined,
    totalKeysExamined: plan.executionStats.totalKeysExamined,
    executionTimeMillis: plan.executionStats.executionTimeMillis
  };
}

try {
  source.measures.aggregate([{ $match: {} }, { $out: scratch.getName() }], { allowDiskUse: true });
  const before = measure(scratch);
  scratch.createIndex({ ruche_id: 1, date: -1 }, { name: "ruche_id_1_date_-1" });
  const after = measure(scratch);
  const earlyPipeline = [
    { $match: { ruche_id: hiveId } },
    { $sort: { date: -1 } },
    { $limit: 100 }
  ];
  const latePipeline = [
    { $sort: { date: -1 } },
    { $match: { ruche_id: hiveId } },
    { $limit: 100 }
  ];
  const earlyPlan = scratch.aggregate(earlyPipeline).explain("executionStats");
  const latePlan = scratch.aggregate(latePipeline).explain("executionStats");
  const earlyResults = scratch.aggregate(earlyPipeline).toArray();
  const lateResults = scratch.aggregate(latePipeline).toArray();
  const earlyWinningPlan = findField(earlyPlan, "winningPlan");
  const lateWinningPlan = findField(latePlan, "winningPlan");
  printjson({
    sourceDocuments: source.measures.countDocuments({}),
    benchmarkCollection: scratch.getName(),
    sameQueryBeforeAndAfter: true,
    beforeIndex: before,
    afterIndex: after,
    matchOrder: {
      matchBeforeSort: {
        pipeline: earlyPipeline,
        explain: planSummary(earlyPlan)
      },
      matchAfterSort: {
        pipeline: latePipeline,
        explain: planSummary(latePlan)
      },
      equivalentResults: JSON.stringify(earlyResults) === JSON.stringify(lateResults),
      sameWinningPlan: JSON.stringify(earlyWinningPlan) === JSON.stringify(lateWinningPlan),
      note: "MongoDB normalizes both pipeline orders to the same winning plan when it can move $match before $sort."
    }
  });
} finally {
  scratch.drop();
}
