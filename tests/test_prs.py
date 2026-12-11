from rocket_releaser.prs import PRs
import pytest
from pytest_mock import MockFixture


class MockGraphQL:

    val = {
        "data": {
            "repository": {
                "commit": {"associatedPullRequests": {"edges": [{"node": None}]}}
            }
        }
    }

    def set_return_val(self, number, body):
        node = {"number": number, "body": body}
        self.val["data"]["repository"]["commit"]["associatedPullRequests"]["edges"][0][
            "node"
        ] = node

    def run_query(self, *args, **kwargs):
        return self.val


m = MockGraphQL()
p = PRs("fake token", "15five", "repoName")


@pytest.fixture(autouse=True)
def mock_graphql(mocker: MockFixture):
    global p

    mocker.patch("rocket_releaser.prs.GraphQL", return_value=m)

    yield

    # reset prs so tests dont affect eachother
    p = PRs("fake token", "15five", "repoName")


def test_pull_request_dicts_should_have_correct_content():
    m.set_return_val(12, "test")

    pull_request_dicts = p.pull_request_dicts(["fake sha"])
    assert len(pull_request_dicts) == 1
    assert pull_request_dicts[0]["number"] == 12
    assert pull_request_dicts[0]["body"] == "test"
    assert pull_request_dicts[0]["deploy_sha"] == "fake sha"


class StackGraphQL:
    """#1 is the bottom of a stack #1 <- #2 <- #3 merged by one merge commit, as gh stack merge does."""

    def __init__(self, children):
        self.children = children

    def run_query(self, query, variables):
        if "base" in variables:
            nodes = self.children.get(variables["base"], [])
            return {"data": {"repository": {"pullRequests": {"nodes": nodes}}}}
        node = {
            "number": 1,
            "title": "bottom",
            "body": "",
            "merged": True,
            "headRefName": "layer_1",
        }
        return {
            "data": {
                "repository": {
                    "commit": {"associatedPullRequests": {"edges": [{"node": node}]}}
                }
            }
        }


def layer(number, head, merge_sha):
    return {
        "number": number,
        "title": f"layer {number}",
        "body": "",
        "merged": True,
        "headRefName": head,
        "mergeCommit": {"oid": merge_sha},
    }


def test_pull_request_dicts_finds_every_stacked_layer(mocker: MockFixture):
    graph_ql = StackGraphQL(
        {
            "layer_1": [
                layer(2, "layer_2", "merge sha"),
                layer(9, "old", "earlier sha"),
            ],
            "layer_2": [layer(3, "layer_3", "merge sha")],
        }
    )
    mocker.patch("rocket_releaser.prs.GraphQL", return_value=graph_ql)

    prs = PRs("fake token", "15five", "repoName").pull_request_dicts(
        ["branch sha", "merge sha"]
    )

    # #9 merged into the reused branch name in an earlier deploy, so it isn't in this one.
    assert sorted(pr["number"] for pr in prs) == [1, 2, 3]
    assert {pr["number"]: pr["deploy_sha"] for pr in prs if pr["number"] > 1} == {
        2: "merge sha",
        3: "merge sha",
    }


def test_pull_request_dicts_unchanged_without_stacked_prs(mocker: MockFixture):
    mocker.patch("rocket_releaser.prs.GraphQL", return_value=StackGraphQL({}))

    prs = PRs("fake token", "15five", "repoName").pull_request_dicts(["branch sha"])

    assert [pr["number"] for pr in prs] == [1]
