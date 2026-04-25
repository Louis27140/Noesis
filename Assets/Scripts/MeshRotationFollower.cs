using UnityEngine;
using UnityEngine.AI;

public class MeshRotationFollower : MonoBehaviour
{
    [SerializeField] private NavMeshAgent agent;
    [SerializeField] private float turnSpeed = 8f;
    [SerializeField] private float velocityThreshold = 0.1f;

    void Update()
    {
        if (agent.velocity.magnitude < velocityThreshold) return;

        Quaternion targetRotation = Quaternion.LookRotation(agent.velocity.normalized);
        transform.rotation = Quaternion.Lerp(transform.rotation, targetRotation, Time.deltaTime * turnSpeed);
    }
}