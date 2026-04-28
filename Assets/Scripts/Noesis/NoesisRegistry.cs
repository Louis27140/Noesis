using UnityEngine;

public class NoesisRegistry : MonoBehaviour
{
    public static NoesisRegistry Instance { get; private set; }

    void Awake()
    {
        if (Instance != null) { Destroy(gameObject); return; }
        Instance = this;
    }

    void Start()
    {
        foreach (var obj in NoesisObject.All)
            RecalculateNearby(obj);
    }

    void Update()
    {
        foreach (var obj in NoesisObject.All)
        {
            if (obj.isStatic) continue;
            if (Vector3.Distance(obj.transform.position, obj.lastPosition) > 0.01f)
            {
                RecalculateNearby(obj);
                obj.lastPosition = obj.transform.position;

                foreach (var other in obj.nearby)
                {
                    var otherObj = NoesisObject.All.Find(o => o.id == other.id);
                    if (otherObj != null) RecalculateNearby(otherObj);
                }
            }
        }
    }

    void RecalculateNearby(NoesisObject obj)
    {
        obj.nearby.Clear();
        foreach (var other in NoesisObject.All)
        {
            if (other == obj) continue;
            float dist = Vector3.Distance(obj.transform.position, other.transform.position);
            if (dist <= obj.contextRadius || dist <= other.contextRadius)
            {
                if (obj.nearby.Exists(n => n.id == other.id)) continue;
                obj.nearby.Add(new NearbyObject
                {
                    id = other.id,
                    name = other.gameObject.name,
                    distance = Mathf.Round(dist * 100f) / 100f,
                    direction = GetRelativeDirection(obj.transform, other.transform)
                });
            }
        }
    }

    public string GetRelativeDirection(Transform from, Transform to)
    {
        Vector3 dir = (to.position - from.position).normalized;

        if (dir.y > 0.7f) return "above";
        if (dir.y < -0.7f) return "below";

        NoesisObject fromObj = from.GetComponent<NoesisObject>();
        Vector3 fwd   = fromObj != null ? fromObj.SemanticForward : Vector3.ProjectOnPlane(from.forward, Vector3.up).normalized;
        Vector3 right = new(fwd.z, 0f, -fwd.x);
        float angle = Mathf.Atan2(Vector3.Dot(dir, right), Vector3.Dot(dir, fwd)) * Mathf.Rad2Deg;

        if (angle > -22.5f && angle <=  22.5f) return "in front";
        if (angle >  22.5f && angle <=  67.5f) return "front right";
        if (angle >  67.5f && angle <= 112.5f) return "right";
        if (angle > 112.5f && angle <= 157.5f) return "back right";
        if (angle >  157.5f || angle <= -157.5f) return "behind";
        if (angle > -157.5f && angle <= -112.5f) return "back left";
        if (angle > -112.5f && angle <=  -67.5f) return "left";
        return "front left";
    }
}
