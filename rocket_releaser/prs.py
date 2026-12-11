import logging
from typing import List, Optional

from .graphql import GraphQL

logger = logging.getLogger(__name__)


class PRs:
    def __init__(self, token: str, repo_owner: str, repo_name: str):
        """
        :param token: GitHub oauth token
        """
        self.token = token
        self.repo_owner = repo_owner
        self.repo_name = repo_name

        self._request_dicts = None

    def clear_cache(self):
        self._request_dicts = None

    def pull_request_dicts(self, deploy_shas: List[str] = []) -> List[dict]:
        """
        gets PR's associated with deploy shas. Cached so calling multiple times won't result in unnecessary API calls.
        """

        # number of associatedPullRequests to pull is entirely arbitrary
        # 99% of cases it should only be 1 anyways
        query = """
query associatedPRs($sha: String, $repo: String!, $owner: String!){
  repository(name: $repo, owner: $owner) {
    commit: object(expression: $sha) {
      ... on Commit {
        associatedPullRequests(first:5){
          edges{
            node{
              title
              number
              body
              merged
              headRefName
            }
          }
        }
      }
    }
  }
}
"""

        if self._request_dicts is None:

            pull_request_dicts: List[dict] = []
            seen = {}

            graph_ql = GraphQL("https://api.github.com/graphql", self.token)

            deploy_shas = set(deploy_shas)  # get rid of duplicates

            for sha in deploy_shas:
                result = graph_ql.run_query(
                    query,
                    {"sha": sha, "repo": self.repo_name, "owner": self.repo_owner},
                )

                try:
                    # 'errors' key is only present in result if there is an error
                    logger.warning(
                        f"error with sha {sha}: " + result["errors"][0]["message"]
                    )
                    continue
                except KeyError:
                    pass

                try:
                    for edge in result["data"]["repository"]["commit"][
                        "associatedPullRequests"
                    ]["edges"]:
                        pr = edge["node"]
                        pr_num = pr["number"]

                        # for logging we record sha we got to this pr from
                        pr["deploy_sha"] = sha

                        # two commits may reference the same PR
                        if pr_num not in seen:
                            pull_request_dicts.append(pr)
                            seen[pr_num] = True
                except TypeError:
                    # this can happen if commit is cherry-picked from local commit not in repo
                    logger.warning(
                        "commit %s not found or has no associated PRs", sha, exc_info=1
                    )

            # GitHub attributes a stack's commits to its bottom PR, so the layers above it are only
            # reachable by walking up the head branches. A layer counts when its merge commit is in
            # this deploy, which also keeps out old PRs on a reused branch name.
            to_walk = list(pull_request_dicts)
            while to_walk:
                for child in self._merged_children(graph_ql, to_walk.pop()):
                    merge_sha = (child.get("mergeCommit") or {}).get("oid")
                    if child["number"] in seen or merge_sha not in deploy_shas:
                        continue
                    child["deploy_sha"] = merge_sha
                    pull_request_dicts.append(child)
                    seen[child["number"]] = True
                    to_walk.append(child)

            self._request_dicts = pull_request_dicts

        return self._request_dicts

    def _merged_children(self, graph_ql: GraphQL, pr: dict) -> List[dict]:
        if not pr.get("headRefName"):
            return []
        query = """
query mergedChildren($base: String!, $repo: String!, $owner: String!){
  repository(name: $repo, owner: $owner) {
    pullRequests(baseRefName: $base, states: MERGED, first: 50) {
      nodes {
        title
        number
        body
        merged
        headRefName
        mergeCommit {
          oid
        }
      }
    }
  }
}
"""
        result = graph_ql.run_query(
            query,
            {
                "base": pr["headRefName"],
                "repo": self.repo_name,
                "owner": self.repo_owner,
            },
        )
        repository = (result.get("data") or {}).get("repository") or {}
        if result.get("errors"):
            logger.warning(
                f"could not look up PRs stacked on #{pr['number']}: {result['errors']}"
            )
        return ((repository.get("pullRequests") or {}).get("nodes")) or []
