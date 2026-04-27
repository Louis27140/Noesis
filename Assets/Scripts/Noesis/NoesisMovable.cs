using UnityEngine;
using UnityEngine.AI;

public enum ObjectLocation {
    World,    // posé dans la scène
    InHand,   // porté par un agent
    Stored    // dans un conteneur/tiroir
}

public class NoesisMovable : MonoBehaviour
{
    public bool isMovable = true;
    public ObjectLocation location = ObjectLocation.World;
    public NoesisAgent carrier { get; private set; }

    public bool IsCarried => carrier != null;

    private NavMeshObstacle _navObstacle;
    private Rigidbody _rb;

    void Start()
    {
        _navObstacle = GetComponent<NavMeshObstacle>();
        _rb = GetComponent<Rigidbody>();
        if (_navObstacle == null)
            Debug.LogWarning($"[Noesis] No NavMeshObstacle found on {name}, which may cause navigation issues.");
    }

    // Appelé avant la navigation vers l'objet pour éviter que la destination soit dans le trou de carving
    public void PrepareForPickup() {
        if (_navObstacle != null) _navObstacle.enabled = false;
    }

    public void PickedUpBy(NoesisAgent agent, Transform hand)
    {
        carrier = agent;
        if (_rb != null) _rb.isKinematic = true;
        transform.SetParent(hand);
        transform.localPosition = Vector3.zero;
        transform.localRotation = Quaternion.identity;
        if (_navObstacle != null) _navObstacle.enabled = false;
    }

    public void Released()
    {
        carrier = null;
        transform.SetParent(null);
        if (_rb != null) {
            _rb.linearVelocity = Vector3.zero;
            _rb.angularVelocity = Vector3.zero;
            _rb.isKinematic = false;
        }
        if (_navObstacle != null) _navObstacle.enabled = true;
    }
}
