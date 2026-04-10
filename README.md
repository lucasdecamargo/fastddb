# FastDDB

A Pydantic-Based DynamoDB Framework for Python

With FastDDB you can easily use your Pydantic models as DynamoDB items with a Repository pattern that comes with:
* Object-based methods for `get`, `list`, `put`, and `delete`.
* Object-based conditional operators.
* Object composition based on sort keys.
* Object aggregation.
* Context manager for transactions.
* Idempotent operations: deleting non-existing object is a success.

Out-of-the-box integration with your Pydantic stack including FastAPI.

## Definitions

* *Item:* raw DynamoDB row item.
* *ObjectClass:* a type to which an item is converted to.
* *Object:* instance of an *ObjectClass*.
* *Attribute:* a child object that composes the parent *ObjectClass*.

## Example

```python
# Domain Models

@pyddb.Object(
    table_name="entities-table",
    pk=["owner_id"],
    sk=[pyddb.Meta.OBJECT_CLASS],
)
class Owner(BaseModel):
    owner_id: str
    name: str

class Dog(BaseModel):
    dog_id: str
    name: str
    breed: str

class DogOwner(BaseModel):
    dog_id: str
    owner_id: str

@pyddb.Attribute(
    Dog,                            # Parent class
    sk=[pyddb.Meta.OBJECT_CLASS]    # pk is inherited from parent
)
class DogAttribute(BaseModel):
    dog_id: str

class DogAppointment(DogAttribute):
    date: datetime.datetime


# Declarative DynamoDB Object Classes

DdbDog = pyddb.Object(
    Dog,
    table_name="entities-table",
    pk=["dog_id"],
    sk=[pyddb.Meta.OBJECT_CLASS],
)

DdbDogOwner = pyddb.Attribute(
    Dog,                            # Parent class
    DogOwner,                       # Attribute class
    entity_class=Owner,             # Aggregation resolution
    sk=[pyddb.Meta.OBJECT_CLASS]    # pk is inherited from parent
)

# Repository usage

session = boto3.Session()
ddb_client = session.client("dynamodb")

repo = pyddb.Repository(ddb_client=ddb_client)

john = Owner(owner_id="owner-1", name="John Doe")
rocky = Dog(dog_id="dog-1", name="Rocky", breed="Dachshund")

rocky_owner = DogOwner(dog_id=rocky.dog_id, owner_id=john.owner_id)

repo.put(john, condition=pyddb.conditions.NotExists(john))
repo.put(rocky, condition=pyddb.conditions.NotExists(Dog, dog_id="dog-1"))
repo.put(rocky_owner, condition=(
        pyddb.conditions.NotExists(rocky_owner) & 
        pyddb.conditions.Exists(john)
    )
)


# Use-Case: Scheduling Appointment

with repo.transaction() as t:
    t.assert(pyddb.conditions.Exists(Dog, dog_id="dog-1"))

    rocky_appointment_1 = DogAppointment(dog_id="dog-1", date=datetime.datetime.fromisoformat('2026-06-13T14:00:00'))
    rocky_appointment_2 = DogAppointment(dog_id="dog-1", date=datetime.datetime.fromisoformat('2026-06-21T14:00:00'))
    
    t.put(rocky_appointment_1)
    t.put(rocky_appointment_2)

    # Transaction is automatically commited


# Aggregation

rocky_appointments_view = repo.aggregate(Dog, owner=DogOwner, appointments=list[DogAppointment], dog_id="dog-1")
print(rocky_appointments_view)
# -> Dog(
# ->   dog_id="dog-1", name="Rocky", breed="Dachshund",
# ->   owner=Owner(owner_id="owner-1", name="John Doe"),  # DogOwner resolves to Owner
# ->   appointments=[
# ->     DogAppointment(dog_id="dog-1", date=datetime.datetime.fromisoformat('2026-06-13T14:00:00')),
# ->     DogAppointment(dog_id="dog-1", date=datetime.datetime.fromisoformat('2026-06-21T14:00:00'),
# ->   ],
# -> )


# Composition

rocky_appointments = repo.list(DogAppointment, rocky)
print(len(rocky_appointments))  # -> 2

repo.delete(rocky)  # deletes all Rocky child objects

rocky_owner = repo.get(DogOwner, dog_id="dog-1")
print(rocky_owner)  # -> null
```
