"""Generated conversation transitions with authorization and history invariants."""
import os
import uuid

import httpx
from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule, run_state_machine_as_test

# Constrain inputs to valid, nonempty human text; malformed input is exercised
# by the independent contract fuzzer.
CONTENT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc")),
    min_size=1, max_size=48,
).filter(lambda value: bool(value.strip()))


def test_generated_membership_message_and_read_sequences(local_client, local_users):
    owner, member, outsider=(local_users[role] for role in ("owner","member","outsider"))

    class Conversation(RuleBasedStateMachine):
        def __init__(self):
            super().__init__()
            self.client=local_client
            self.other=httpx.Client(base_url=os.environ["SECOND_BASE_URL"],timeout=10,trust_env=False)
            self.cid=self.client.post('/chats/group',headers=owner["headers"],json={
                "name":"stateful-"+uuid.uuid4().hex[:8],"member_ids":[member["id"]],
            }).raise_for_status().json()["id"]
            self.path=f"/chats/{self.cid}"
            self.joined=True
            self.rows={}
            self.requests={}
            self.read_through=0

        def send(self,user,content):
            request={"content":content,"client_id":str(uuid.uuid4())}
            response=self.client.post(self.path+"/messages",headers=user["headers"],json=request)
            if user is member and not self.joined:
                assert response.status_code==403
                return
            assert response.status_code==201
            row=response.json()
            assert row["id"] not in self.rows
            self.rows[row["id"]]=content
            self.requests[row["id"]]=(user,request)

        @rule(content=CONTENT)
        def owner_writes(self,content):
            self.send(owner,content)

        @rule(content=CONTENT)
        def member_writes(self,content):
            self.send(member,content)

        @precondition(lambda self: bool(self.rows))
        @rule(data=st.data())
        def repeat_write_on_other_worker(self,data):
            mid=data.draw(st.sampled_from(sorted(self.rows)))
            user,request=self.requests[mid]
            if user is member and not self.joined:
                return
            response=self.other.post(self.path+"/messages",headers=user["headers"],json=request).raise_for_status().json()
            assert response["id"]==mid and response["deduplicated"] is True

        @precondition(lambda self: bool(self.rows))
        @rule(data=st.data())
        def delete_own_message(self,data):
            mid=data.draw(st.sampled_from(sorted(self.rows)))
            user,_=self.requests[mid]
            if user is member and not self.joined:
                return
            self.client.delete(self.path+f"/messages/{mid}",headers=user["headers"]).raise_for_status()
            del self.rows[mid]
            del self.requests[mid]

        @precondition(lambda self: self.joined)
        @rule()
        def remove_member(self):
            self.client.delete(self.path+f"/members/{member['id']}",headers=owner["headers"]).raise_for_status()
            self.joined=False
            self.read_through=0

        @precondition(lambda self: not self.joined)
        @rule()
        def rejoin(self):
            self.other.post(self.path+"/members",headers=owner["headers"],json={"user_id":member["id"]}).raise_for_status()
            self.joined=True
            self.read_through=0

        @precondition(lambda self: self.joined and bool(self.rows))
        @rule(data=st.data())
        def read_out_of_order(self,data):
            mid=data.draw(st.sampled_from(sorted(self.rows)))
            self.other.post(self.path+"/read",headers=member["headers"],json={"message_id":mid}).raise_for_status()
            state=next(x for x in self.client.get('/chats/',headers=member["headers"]).raise_for_status().json()["chats"]
                       if x["id"]==self.cid)
            assert state["read_through"]>=max(mid,self.read_through)
            self.read_through=state["read_through"]

        @invariant()
        def exact_history_and_membership(self):
            endpoint=self.path+"/messages?scope=timeline&mark_read=false"
            history=self.other.get(endpoint,headers=owner["headers"]).raise_for_status().json()["messages"]
            assert [(r["id"],r["content"]) for r in history]==list(self.rows.items())[::-1]
            response=self.other.get(endpoint,headers=member["headers"])
            if self.joined:
                assert response.status_code==200
                assert [(r["id"],r["content"]) for r in response.json()["messages"]]==list(self.rows.items())[::-1]
            else:
                assert response.status_code==403
            assert self.other.get(endpoint,headers=outsider["headers"]).status_code==403

        def teardown(self):
            try:
                self.client.delete(self.path,headers=owner["headers"]).raise_for_status()
            finally:
                self.other.close()

    run_state_machine_as_test(Conversation,settings=settings(max_examples=6,stateful_step_count=18,deadline=None,database=None))
