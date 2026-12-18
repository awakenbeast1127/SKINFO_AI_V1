

/**
 * Skinfo AI Local Recommendation Engine — Version 2
 *
 * Ranks opportunities using:
 * 1. Interest alignment
 * 2. Goal alignment
 */

export function rankOpportunities(
  opportunities,
  profileInterests,
  profileGoals
) {
  const interests = Array.isArray(profileInterests)
    ? profileInterests
    : [];

  const goals = Array.isArray(profileGoals)
    ? profileGoals
    : [];

  const ranked = opportunities.map((opportunity) => {

    // Find matching interests.
    const matchedInterests = opportunity.interestTags.filter(
      (tag) => interests.includes(tag)
    );

    // Find matching goals.
    const matchedGoals = opportunity.goalTags.filter(
      (tag) => goals.includes(tag)
    );

    // Count both types of matches.
    const interestMatchCount = matchedInterests.length;
    const goalMatchCount = matchedGoals.length;

    const totalMatchCount =
      interestMatchCount + goalMatchCount;

    return {
      ...opportunity,

      matchedInterests,
      matchedGoals,

      interestMatchCount,
      goalMatchCount,
      totalMatchCount,
    };
  });

  // Highest combined match count comes first.
  ranked.sort(
    (a, b) => b.totalMatchCount - a.totalMatchCount
  );

  return ranked;
}
